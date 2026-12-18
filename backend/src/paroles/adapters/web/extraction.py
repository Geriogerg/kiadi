# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a page says (roadmap S21, ADR-0034 points 2 and 16).

``read_page`` reduces a page to its article with trafilatura, after the social posts embedded in
it are taken out: paragraphs, the quotations it sets apart (``<blockquote>``), never the reader
comments. It also keeps everything a reader sees (``full_text``), and says whether a paywall cut
the article (structured data, or a subscription notice inside the article) or the page could not
be read at all (an anti-robot page, an application that needs JavaScript, with almost no text).
``read_tweet`` reads the text of a tweet from the HTML that oEmbed returns, without its links
and its signature.

``extract_page`` reads a page in a child process, without network and within a time limit:
trafilatura never downloads anything (the fetcher, with its checks, is the only way to the
network), and a page built to stall the parser only costs its time limit.
"""

import contextlib
import importlib.metadata
import json
import logging
import multiprocessing
import os
import re
import socket
import sys
import warnings
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, cast

from lxml import etree
from lxml import html as lxml_html

from paroles.adapters.web.tweet_embed import tweet_block, tweet_paragraph
from paroles.domain.entry_format import remove_hidden
from paroles.domain.quote_match import PageText, Paragraph

if TYPE_CHECKING:  # the reading child imports this module: it needs no settings
    from paroles.settings import Settings

with warnings.catch_warnings():
    # urllib3, which trafilatura imports for its downloader (never used), warns that SOCKS
    # proxies need another package.
    warnings.filterwarnings("ignore", message="SOCKS support in urllib3")
    from trafilatura import extract

READ_IN_FULL_WORDS = 120
TITLE_MAX_CHARS = 300  # longer, it is no title a source could show
_EMBEDDED = (
    "//blockquote[contains(concat(' ', normalize-space(@class), ' '), ' twitter-tweet ')]"
    " | //blockquote[contains(@class, 'instagram-media')]"
    " | //blockquote[contains(@class, 'tiktok-embed')]"
    " | //*[contains(@class, 'fb-post')]"
    " | //iframe"
)
_HIDDEN_TAGS = ("script", "style", "template")
_BLOCKS = frozenset({"p", "head", "item", "cell", "quote"})
_WORD = re.compile(r"\w+")
_PAYWALL_NOTICE = re.compile(
    r"réservée? aux abonnés|réservés aux abonnés|la suite est réservée|pour lire la suite"
    r"|abonnez-vous pour lire|article réservé|contenu réservé"
    r"|il vous reste \d+\s?% de cet article",
    re.IGNORECASE,
)
_UNREADABLE = re.compile(
    # An anti-robot page.
    r"vérification que votre connexion|checking your browser|checking if the site connection"
    r"|just a moment|un instant…"
    # An application that shows nothing without JavaScript, in any wording of the request.
    r"|\b(?:activ\w*|enable|turn\s+on|switch\s+on)\s+(?:le\s+)?javascript\b"
    r"|\bjavascript\s+(?:doit\s+être\s+activé|est\s+(?:désactivé|requis|nécessaire|obligatoire)"
    r"|is\s+(?:disabled|required|needed|off))"
    r"|\b(?:requires?|needs?|nécessite)\s+(?:le\s+)?javascript\b",
    re.IGNORECASE,
)
_LINK_TEXT = re.compile(r"^(?:https?://|www\.|pic\.twitter\.com/)", re.IGNORECASE)
_QUIET_LOGGERS = ("trafilatura", "htmldate", "courlan", "charset_normalizer", "urllib3")


def _parse(html: str) -> Any:
    return lxml_html.document_fromstring(html)


def _visible_text(root: Any) -> str:
    """The text of every element of the body but scripts and styles, a line per block."""
    body = root.find("body")
    if body is None:
        return ""
    for element in body.iter(*_HIDDEN_TAGS):
        element.text = None
    return "\n".join(
        line for line in (part.strip() for part in body.itertext()) if line
    )  # one line per text node: blocks never run together


def _block_text(element: Any) -> str:
    parts: list[str] = [element.text or ""]
    for child in element:
        parts.append("\n" if child.tag == "lb" else _block_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _in_quote(element: Any) -> bool:
    return element.tag == "quote" or any(a.tag == "quote" for a in element.iterancestors())


def _paragraphs(document: str | None) -> tuple[Paragraph, ...]:
    if not document:
        return ()
    root = etree.fromstring(document.encode())
    main = root.find("main")
    if main is None:
        return ()
    found: list[Paragraph] = []
    for element in main.iter(*_BLOCKS):
        if any(child.tag in _BLOCKS for child in element.iterdescendants()):
            continue  # its inner blocks are read on their own
        text = _block_text(element).strip()
        if text:
            found.append(Paragraph(text=text, quote=_in_quote(element)))
    return tuple(found)


def _walk(value: object) -> Iterator[tuple[str, object]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key), item
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def _structured_paywall(root: Any) -> bool:
    """Structured data that says the article is not free (Google's paywall markup)."""
    for script in root.iter("script"):
        if (script.get("type") or "").strip().lower() != "application/ld+json":
            continue
        try:
            data = json.loads(script.text or "")
        except ValueError:
            continue
        for key, value in _walk(data):
            if key == "isAccessibleForFree" and str(value).strip().lower() == "false":
                return True
    return False


def _clean_title(title: str) -> str | None:
    """The title as a reader sees it: one line, without hidden characters; None if empty or
    too long to be one."""
    cleaned = " ".join(remove_hidden(title).split())
    return cleaned if 0 < len(cleaned) <= TITLE_MAX_CHARS else None


def read_page(html: str) -> PageText:
    """What a page says: its article, everything a reader sees, and whether it was cut by a
    paywall or could not be read. Never touches the network."""
    root = _parse(html)
    title = root.findtext(".//title") or ""
    noscript = " ".join(element.text_content() for element in root.iter("noscript"))
    full_text = _visible_text(_parse(html))
    paywalled = _structured_paywall(root)
    for element in root.xpath(_EMBEDDED):
        element.drop_tree()
    document = extract(
        root,
        output_format="xml",
        include_comments=False,
        include_tables=True,
        include_formatting=False,
        include_links=False,
        include_images=False,
        with_metadata=False,
        deduplicate=False,
    )
    paragraphs = _paragraphs(document)
    article = "\n".join(paragraph.text for paragraph in paragraphs)
    words = len(_WORD.findall(article))
    unreadable = words < READ_IN_FULL_WORDS and bool(
        _UNREADABLE.search(" ".join((title, noscript, full_text)))
    )
    return PageText(
        paragraphs=paragraphs,
        full_text=full_text,
        paywalled=paywalled or bool(_PAYWALL_NOTICE.search(article)),
        unreadable=unreadable,
        title=_clean_title(title),
    )


def _tweet_text(element: Any) -> str:
    parts: list[str] = [element.text or ""]
    for child in element:
        if child.tag == "br":
            parts.append("\n")
        elif child.tag == "a" and _LINK_TEXT.match(child.text_content().strip()):
            parts.append("\n")  # a link or a picture: a boundary, never words of the tweet
        else:
            parts.append(_tweet_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def read_tweet(html: str) -> PageText:
    """The text of a tweet, from oEmbed's HTML: the paragraph of the tweet's blockquote (the one
    the oEmbed reader checks, ``tweet_embed``), its hashtags and mentions kept as words, its links
    and pictures left out, without the signature."""
    block = tweet_block(html)
    paragraph = None if block is None else tweet_paragraph(block)
    if paragraph is None:
        return PageText(paragraphs=())
    text = _tweet_text(paragraph).strip()
    return PageText(paragraphs=(Paragraph(text=text),) if text else ())


def _reader_version() -> str:
    return f"trafilatura/{importlib.metadata.version('trafilatura')}"


class InProcessReader:
    """The page reader, in this process: for pages that are not a stranger's, such as those of
    the evaluation set (written for it). Production reads a fetched page with ``extract_page``."""

    @property
    def version(self) -> str:
        return _reader_version()

    def read_page(self, html: str) -> PageText | None:
        return read_page(html)

    def read_tweet(self, html: str) -> PageText:
        return read_tweet(html)


class NoNetworkError(OSError):
    """The child that reads a page tried to reach the network."""


def _refused(*_args: object, **_kwargs: object) -> Any:
    raise NoNetworkError("no network while reading a page")


# The functions of ``socket`` the reading child replaces.
REFUSED = ("socket", "create_connection", "getaddrinfo", "socketpair")


def refuse_network() -> None:
    """Make every new connection of this process fail: the reading child never needs one."""
    for name in REFUSED:
        setattr(socket, name, _refused)


def _child(connection: Any, html: str) -> None:  # pragma: no cover (runs in the child)
    refuse_network()
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    # Nothing the parser prints (it may quote the page) reaches the worker's output.
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 (lives with the child)
    try:
        connection.send(read_page(html))
    finally:
        connection.close()


def extract_page(html: str, *, timeout_s: float) -> PageText | None:
    """``read_page`` in a child process, without network; None if it takes longer than
    ``timeout_s`` or the child fails."""
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    child = context.Process(target=_child, args=(sender, html), daemon=True)
    child.start()
    sender.close()
    try:
        if receiver.poll(timeout_s):
            with contextlib.suppress(EOFError):
                return cast("PageText", receiver.recv())
        return None
    finally:
        if child.is_alive():
            child.terminate()
        child.join(timeout=5)
        receiver.close()


class ChildProcessReader:
    """The page reader of production: a fetched page, a stranger's, is read by ``extract_page``
    in a child process without network, within ``timeout_s``; a tweet, the few lines of HTML
    oEmbed returns, in this process."""

    def __init__(self, *, timeout_s: float) -> None:
        self._timeout_s = timeout_s

    @property
    def version(self) -> str:
        return _reader_version()

    def read_page(self, html: str) -> PageText | None:
        return extract_page(html, timeout_s=self._timeout_s)

    def read_tweet(self, html: str) -> PageText:
        return read_tweet(html)


def page_reader(settings: "Settings") -> ChildProcessReader:
    """The reader of fetched pages the settings describe; the only place that reads the
    settings of the reader."""
    return ChildProcessReader(timeout_s=settings.extraction_timeout_s)
