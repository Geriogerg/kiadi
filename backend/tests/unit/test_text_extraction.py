# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading what a page says (roadmap S21, ADR-0034 points 2 and 16): the article without its
comments or embedded posts, the quotations it sets apart, whether a paywall cut it or it could
not be read, and a tweet's own text. Synthetic pages of fictional persons and sites."""

import ast
import socket
from pathlib import Path

import pytest

from paroles.adapters.web import extraction
from paroles.adapters.web.extraction import (
    ChildProcessReader,
    InProcessReader,
    extract_page,
    page_reader,
    read_page,
    read_tweet,
)
from paroles.settings import Settings

SRC = Path(__file__).resolve().parents[2] / "src" / "paroles"

BODY = "".join(
    f"<p>Le conseil régional a examiné le budget des lycées pendant toute la matinée, "
    f"chapitre après chapitre, sans incident notable (paragraphe {n}).</p>"
    for n in range(1, 9)
)
LEAD = (
    "<p>La présidente a tranché. « Nous ouvrirons douze classes l’an prochain. » "
    "Elle a quitté la salle.</p>"
)
EMBEDDED = (
    '<blockquote class="twitter-tweet"><p lang="fr" dir="ltr">Un message publié ailleurs que '
    "dans l’article.</p>&mdash; Compte Fictif (@compte_fictif) "
    '<a href="https://twitter.com/compte_fictif/status/1890000000000000001">March 3, 2027</a>'
    "</blockquote>"
)
ARTICLE = f"""<!doctype html><html lang="fr"><head><title>Lycées : le budget voté</title>
<script type="application/ld+json">{{"@type": "NewsArticle", "headline": "Le budget"}}</script>
</head><body>
<header><nav><a href="/">Accueil</a> <a href="/politique">Politique</a></nav></header>
<div class="cookie-banner">Nous utilisons des cookies pour mesurer l’audience du site.</div>
<main><article><h1>Lycées : le budget voté</h1>
{LEAD}
{BODY}
<blockquote>Les familles attendent ce geste depuis longtemps.</blockquote>
{EMBEDDED}
</article></main>
<section id="comments"><h2>Commentaires</h2>
<div class="comment"><p>Enfin une bonne nouvelle pour les familles du canton.</p></div>
</section>
<footer><a href="/mentions">Mentions légales</a></footer>
</body></html>"""


def texts(html: str) -> list[str]:
    return [paragraph.text for paragraph in read_page(html).paragraphs]


def test_the_article_leaves_comments_and_embedded_posts_out_but_the_page_keeps_them() -> None:
    page = read_page(ARTICLE)
    article = " ".join(paragraph.text for paragraph in page.paragraphs)

    assert "« Nous ouvrirons douze classes l’an prochain. »" in article
    assert "paragraphe 8" in article
    assert "Enfin une bonne nouvelle" not in article
    assert "publié ailleurs" not in article
    assert "Nous utilisons des cookies" not in article
    assert "Enfin une bonne nouvelle" in page.full_text
    assert "publié ailleurs" in page.full_text
    assert not page.paywalled
    assert not page.unreadable


# S21 (ADR-0034 point 8): a new source takes the title its page gives itself.
@pytest.mark.parametrize(
    ("head", "title"),
    [
        ("<title>Lycées : le budget voté</title>", "Lycées : le budget voté"),
        ("<title>\n  Lycées :\tle budget\u200b voté  \n</title>", "Lycées : le budget voté"),
        ("<title>   </title>", None),
        ("", None),
        (f"<title>{'mot ' * 100}</title>", None),  # no title is that long
    ],
)
def test_the_title_of_a_page_is_kept_once_cleaned(head: str, title: str | None) -> None:
    page = read_page(f"<html><head>{head}</head><body>{LEAD}{BODY}</body></html>")

    assert page.title == title


def test_a_blockquote_is_a_quotation() -> None:
    quoted = [p for p in read_page(ARTICLE).paragraphs if p.quote]

    assert [p.text for p in quoted] == ["Les familles attendent ce geste depuis longtemps."]


@pytest.mark.parametrize(
    "marker",
    [
        '<script type="application/ld+json">{"@type": "NewsArticle", '
        '"isAccessibleForFree": false}</script>',
        '<script type="application/ld+json">[{"@type": "NewsArticle", "hasPart": '
        '{"@type": "WebPageElement", "isAccessibleForFree": "False"}}]</script>',
        '<p class="paywall">Il vous reste 72 % de cet article à lire. La suite est réservée '
        "aux abonnés.</p>",
    ],
)
def test_a_paywall_is_seen_from_its_structured_data_or_its_notice(marker: str) -> None:
    html = ARTICLE.replace("</article>", f"{marker}</article>")

    assert read_page(html).paywalled


def test_a_subscription_link_in_the_header_is_no_paywall() -> None:
    html = ARTICLE.replace(
        "</nav>", " <a href='/abo'>S’abonner</a> Déjà abonné ? Se connecter</nav>"
    )

    assert not read_page(html).paywalled


@pytest.mark.parametrize(
    "body",
    [
        "<h1>Un instant…</h1><p>Vérification que votre connexion est sécurisée.</p>"
        "<p>Activez JavaScript et les cookies pour continuer.</p><p>Ray ID : 8f2a1c</p>",
        '<div id="root"></div><noscript>Activez JavaScript pour afficher ce site.</noscript>'
        '<script src="/static/app.js"></script>',
    ],
)
def test_an_anti_robot_page_or_an_application_shell_is_unreadable(body: str) -> None:
    page = read_page(f"<html><head><title>Un instant…</title></head><body>{body}</body></html>")

    assert page.unreadable


@pytest.mark.parametrize(
    "notice",
    [
        "Il faut activer JavaScript dans votre navigateur.",
        "JavaScript doit être activé pour lire cette page.",
        "Le JavaScript est désactivé : ce site ne peut pas s'afficher.",
        "This site requires JavaScript.",
        "Please enable JavaScript to continue.",
        "Ce service nécessite JavaScript.",
    ],
)
def test_an_application_shell_is_unreadable_whatever_its_title(notice: str) -> None:
    html = (
        "<html><head><title>Le Courrier du Val</title></head><body>"
        f'<div id="app"></div><noscript>{notice}</noscript>'
        '<script type="module" src="/assets/main.js"></script></body></html>'
    )

    assert read_page(html).unreadable


def test_a_short_article_that_mentions_javascript_is_still_read() -> None:
    html = ARTICLE.replace("</article>", "<p>Activez JavaScript pour voir la vidéo.</p></article>")

    assert not read_page(html).unreadable


TWEET = (
    '<blockquote class="twitter-tweet"><p lang="fr" dir="ltr">Le budget des collèges est voté. '
    'Soutien aux <a href="https://twitter.com/hashtag/enseignants?src=hash">#enseignants</a> !'
    '<br><br>Le détail : <a href="https://t.co/AbCdEf1234">https://t.co/AbCdEf1234</a> '
    '<a href="https://t.co/Xy12Ab34Cd">pic.twitter.com/Xy12Ab34Cd</a></p>&mdash; Maëlle '
    'Lescarbat (@MLescarbat) <a href="https://twitter.com/MLescarbat/status/1890000000000000002'
    '?ref_src=twsrc%5Etfw">March 3, 2027</a></blockquote>\n'
    '<script async src="https://platform.twitter.com/widgets.js" charset="utf-8"></script>\n'
)


def test_a_tweet_reads_as_its_own_text_without_links_or_signature() -> None:
    page = read_tweet(TWEET)

    (paragraph,) = page.paragraphs
    assert paragraph.text.startswith("Le budget des collèges est voté. Soutien aux #enseignants !")
    assert "\nLe détail :" in paragraph.text
    assert "t.co" not in paragraph.text
    assert "pic.twitter.com" not in paragraph.text
    assert "Lescarbat" not in paragraph.text
    assert "March" not in paragraph.text


_SIGNED = (
    '&mdash; Compte Fictif (@compte_fictif) <a href="https://twitter.com/compte_fictif/status/'
    '1890000000000000001">February 13, 2025</a>'
)


# Review of part e: the words read are those of the paragraph the oEmbed reader checks (the
# first direct paragraph of the first blockquote.twitter-tweet), never another one before it.
@pytest.mark.parametrize(
    "html",
    [
        '<blockquote class="twitter-tweet"><div><p>Mots d’un autre compte fictif.</p></div>'
        f'<p lang="fr">Mes propres mots fictifs.</p>{_SIGNED}</blockquote>',
        '<blockquote class="autre"><p>Mots d’un autre compte fictif.</p></blockquote>'
        f'<blockquote class="twitter-tweet"><p lang="fr">Mes propres mots fictifs.</p>{_SIGNED}'
        "</blockquote>",
    ],
    ids=["nested-paragraph-first", "another-blockquote-first"],
)
def test_a_tweet_reads_the_paragraph_of_its_own_embed_only(html: str) -> None:
    assert [paragraph.text for paragraph in read_tweet(html).paragraphs] == [
        "Mes propres mots fictifs."
    ]


def test_trafilatura_is_imported_by_the_page_reader_only_and_never_downloads() -> None:
    """The page fetcher (ADR-0034 point 16) is the only way to the network: trafilatura's own
    downloader would skip its checks."""
    importers: list[str] = []
    downloads: list[str] = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("trafilatura"):
                importers.append(path.name)
                downloads += [
                    f"{path.name}: {alias.name}"
                    for alias in node.names
                    if alias.name not in {"extract", "bare_extraction"}
                ]
            elif isinstance(node, ast.Import) and any(
                alias.name.startswith("trafilatura") for alias in node.names
            ):
                importers.append(path.name)
                downloads.append(f"{path.name}: import trafilatura")
    assert set(importers) == {"extraction.py"}
    assert downloads == []


def test_the_reading_child_has_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in extraction.REFUSED:
        monkeypatch.setattr(socket, name, getattr(socket, name))  # restored after the test

    extraction.refuse_network()

    with pytest.raises(OSError, match="no network"):
        socket.create_connection(("192.0.2.1", 80), timeout=0.1)
    with pytest.raises(OSError, match="no network"):
        socket.socket()


@pytest.mark.slow
def test_a_page_is_read_in_a_child_process_and_a_slow_reading_gives_nothing() -> None:
    page = extract_page(ARTICLE, timeout_s=30)

    assert page is not None
    assert any("douze classes" in paragraph.text for paragraph in page.paragraphs)
    assert extract_page(ARTICLE, timeout_s=0.001) is None


# S21 (ADR-0034 point 16): production reads a stranger's page in a child process, within the
# limit of its settings; a tweet's few lines of oEmbed HTML are read in process.
def test_production_reads_a_page_in_a_child_within_its_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, float]] = []

    def in_a_child(html: str, *, timeout_s: float) -> None:
        asked.append((html, timeout_s))

    monkeypatch.setattr(extraction, "extract_page", in_a_child)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://u:p@127.0.0.1:5432/d",  # type: ignore[arg-type]  # parsed
        extraction_timeout_s=7,
    )

    reader = page_reader(settings)

    assert isinstance(reader, ChildProcessReader)
    assert not isinstance(reader, InProcessReader)
    assert reader.read_page(ARTICLE) is None
    assert asked == [(ARTICLE, 7)]
    assert reader.version == InProcessReader().version
    tweet = reader.read_tweet(
        '<blockquote class="twitter-tweet"><p>Douze classes de plus.</p></blockquote>'
    )
    assert [paragraph.text for paragraph in tweet.paragraphs] == ["Douze classes de plus."]
