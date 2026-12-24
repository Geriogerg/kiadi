# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a contributor proposes, and the entry ``paroles.statement/1`` it becomes (roadmap S20,
ADR-0033). Pure functions, no I/O.

A contribution is stored as an entry of the one format every statement enters by
(docs/11-format-entree.md): the pipeline then writes it as it writes an import. The contributor
names the person, the words, their language and source; the rest is fixed here, never chosen:
a short quotation keeps the rights of its source (``all-rights-reserved``), the attribution is
the contributor's (``manual``), and the trust of a publisher comes from the registry when the
contribution is decided.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from pydantic import ValidationError

from paroles.domain.entry_format import (
    FORMAT_V1,
    HIDDEN_CHARACTER,
    TEXT_TOO_LONG,
    EntryV1,
    Licence,
    PartialDate,
)
from paroles.domain.enums import AttributionMethod, SourceKind
from paroles.domain.errors import ProposalRefusal, ProposalRefusedError
from paroles.domain.recordings import is_recording_address
from paroles.domain.x_addresses import is_x_copy, is_x_host, parse_tweet

CONTRIBUTION_ADAPTER = "contribution"  # provenance.adapter of every contributed entry
PAYLOAD_VERSION = 1  # the version of what a contributor proposes; stored with the contribution


# --- The source: the page of a public site --------------------------------------------------------

R = ProposalRefusal
_URL = ("source", "url")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# The last label of a public name: letters, or an internationalized name in its ASCII form. An
# address of a machine in any of its forms (127.0.0.1, 127.1, 0x7f.0.0.1, 2130706433) ends with
# digits, and is refused with it.
_TOP_LABEL = re.compile(r"[a-z]{2,63}|xn--[a-z0-9-]{1,59}")
# Names that are never a public site: special-use names (RFC 6761, 6762, 7686, 8375, 9476) and
# the names of private networks (all six of RFC 6762, appendix G).
_PRIVATE_NAMES = frozenset(
    {
        "alt",
        "arpa",
        "corp",
        "example",
        "home",
        "internal",
        "intranet",
        "invalid",
        "lan",
        "local",
        "localdomain",
        "localhost",
        "onion",
        "private",
        "test",
    }
)
# Parameters that say who shared a link or how it was found, never which page it is.
_TRACKING = frozenset(
    {"dclid", "fbclid", "gbraid", "gclid", "igshid", "mc_cid", "mc_eid", "msclkid", "si", "wbraid"}
)
_NOT_A_PAGE = "the source must be the address of a page: http or https and the name of a site"
_NOT_PUBLIC = (
    "the source must be a page of a public site, named by its domain (no address, no port)"
)
_NO_ACCOUNT = "the address of a source carries no user name or password"


def _public_host(host: str) -> str:
    if not host.isascii():
        raise ProposalRefusedError(
            _URL, _NOT_PUBLIC, R.NOT_PUBLIC
        )  # an internationalized name: its xn-- form
    labels = host.split(".")
    if (
        len(labels) < 2  # noqa: PLR2004 (a name and its domain at least)
        or not all(_LABEL.fullmatch(label) for label in labels)
        or not _TOP_LABEL.fullmatch(labels[-1])
        or labels[-1] in _PRIVATE_NAMES
        or len(host) > 253  # noqa: PLR2004 (the longest domain name)
    ):
        raise ProposalRefusedError(_URL, _NOT_PUBLIC, R.NOT_PUBLIC)
    return host


def _without_tracking(query: str) -> str:
    kept = []
    for part in query.split("&"):
        key = part.split("=", 1)[0].lower()
        if part and not key.startswith("utm_") and key not in _TRACKING:
            kept.append(part)
    return "&".join(kept)


def public_page(url: str) -> str:
    """The address of the page, as a reader would type it.

    Raises:
        ProposalRefusedError: If it is not the page of a public site.
    """
    if any(character.isspace() or character == "\\" for character in url):
        raise ProposalRefusedError(_URL, _NOT_A_PAGE, R.NOT_A_PAGE)
    try:
        parts = urlsplit(url)
    except ValueError:  # a bracket left open: an address of a machine, never a public name
        raise ProposalRefusedError(_URL, _NOT_PUBLIC, R.NOT_PUBLIC) from None
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.netloc:
        raise ProposalRefusedError(_URL, _NOT_A_PAGE, R.NOT_A_PAGE)
    if "@" in parts.netloc:
        raise ProposalRefusedError(_URL, _NO_ACCOUNT, R.CREDENTIALS)
    host = parts.netloc.lower()  # without user nor port, the authority is the host
    if ":" in host or "[" in host:
        raise ProposalRefusedError(_URL, _NOT_PUBLIC, R.NOT_PUBLIC)
    return urlunsplit(
        (scheme, _public_host(host), parts.path or "/", _without_tracking(parts.query), "")
    )


# --- An address of X: a tweet only (ADR-0030, ADR-0034 points 13 and 14) --------------------------

_NOT_A_TWEET = (
    "an address of X must be the address of a tweet: https://x.com/<account>/status/<number>"
)
_A_COPY_OF_X = "a copy of a page of X is not read: give its address on x.com"
_TWEET_KIND = "a tweet is a social post"
_TWEET_DAY = "the day of a tweet comes from the tweet: leave the date out"


def _x_source(url: str, kind: SourceKind, spoken_at: PartialDate | None) -> str | None:
    """The address a tweet is proposed at, without what X adds to a link it shares; None for
    an address that is not of X nor a copy of it.

    Raises:
        ProposalRefusedError: If it is a copy of X, an address of X that is not a tweet's, or
            a tweet proposed as another kind of source or with a date.
    """
    if is_x_copy(url):
        raise ProposalRefusedError(_URL, _A_COPY_OF_X, R.COPY_OF_X)
    host = urlsplit(url).hostname
    if host is None or not is_x_host(host):
        return None
    if parse_tweet(url) is None:
        raise ProposalRefusedError(_URL, _NOT_A_TWEET, R.NOT_A_TWEET)
    if kind is not SourceKind.SOCIAL_POST:
        raise ProposalRefusedError(("source", "kind"), _TWEET_KIND, R.TWEET_KIND)
    if spoken_at is not None:
        raise ProposalRefusedError(("spoken_at",), _TWEET_DAY, R.TWEET_DATE)
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


# --- The proposal --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MediaSpan:
    """Where the words are in an audio or a video, in milliseconds from its start."""

    start_ms: int
    end_ms: int


MEDIA_KINDS = frozenset({SourceKind.AUDIO, SourceKind.VIDEO})
MAX_MEDIA_MS = 24 * 60 * 60 * 1_000  # the longest audio or video a moment is taken from: a day
_TIMESTAMP = ("timestamp",)
# The server never reads a recording (S22): heard words wait for a moderator at their moment.
_RECORDING_KIND = "the address of a recording is proposed as an audio or a video, with its moment"


def _checked_span(kind: SourceKind, span: MediaSpan | None) -> MediaSpan | None:
    """Words in an audio or a video are found by their moment in it; a text has none to give."""
    if kind not in MEDIA_KINDS:
        if span is not None:
            raise ProposalRefusedError(
                _TIMESTAMP, "only an audio or a video has a moment", R.MOMENT_NOT_ALLOWED
            )
        return None
    if span is None:
        raise ProposalRefusedError(
            _TIMESTAMP, "words in an audio or a video need their moment", R.MOMENT_MISSING
        )
    if span.start_ms < 0:
        raise ProposalRefusedError(
            (*_TIMESTAMP, "start_ms"), "a moment starts at 0 or later", R.MOMENT_NEGATIVE
        )
    if span.end_ms > MAX_MEDIA_MS:
        raise ProposalRefusedError(
            (*_TIMESTAMP, "end_ms"), "a moment ends within a day", R.MOMENT_BEYOND_A_DAY
        )
    if span.start_ms >= span.end_ms:
        raise ProposalRefusedError(_TIMESTAMP, "a moment ends after it starts", R.MOMENT_REVERSED)
    return span


@dataclass(frozen=True, slots=True)
class StatementProposal:
    """The words of one person in one source, as a contributor proposes them."""

    text: str
    language: str
    source_url: str
    source_kind: SourceKind
    spoken_at: PartialDate | None = None
    timestamp: MediaSpan | None = None


def proposal_entry(
    proposal: StatementProposal,
    *,
    wikidata_qid: str,
    submitted_at: datetime,
    max_quote_chars: int,
) -> EntryV1:
    """The entry a proposal becomes.

    Raises:
        ProposalRefusedError: If the proposal breaks a rule.
    """
    span = _checked_span(proposal.source_kind, proposal.timestamp)
    url = public_page(proposal.source_url)
    if proposal.source_kind not in MEDIA_KINDS and is_recording_address(url):
        raise ProposalRefusedError(("source", "kind"), _RECORDING_KIND, R.RECORDING_KIND)
    url = _x_source(url, proposal.source_kind, proposal.spoken_at) or url
    data: dict[str, object] = {
        "format": FORMAT_V1,
        "person": {"wikidata_qid": wikidata_qid},
        "text": proposal.text,
        "language": proposal.language,
        "spoken_at": None if proposal.spoken_at is None else proposal.spoken_at.written(),
        "source": {
            "url": url,
            "kind": proposal.source_kind.value,
            "license": Licence.ALL_RIGHTS_RESERVED.value,
        },
        "locator": None if span is None else {"start_ms": span.start_ms, "end_ms": span.end_ms},
        "attribution": {"method": AttributionMethod.MANUAL.value},
        "provenance": {
            "adapter": CONTRIBUTION_ADAPTER,
            "adapter_version": str(PAYLOAD_VERSION),
            "retrieved_at": submitted_at.isoformat(),
        },
    }
    present = {key: value for key, value in data.items() if value is not None}
    try:
        return EntryV1.model_validate(present, context={"max_text_chars": max_quote_chars})
    except ValidationError as error:
        first = error.errors(include_input=False, include_url=False)[0]
        raise ProposalRefusedError(
            _proposal_field(first["loc"]),
            first["msg"],
            _FORMAT_REASONS.get(first["type"], R.MALFORMED),
        ) from None


# Why the format refused a field, by the type of its error: anything else is malformed.
_FORMAT_REASONS = {
    "missing": R.EMPTY,
    "string_too_short": R.EMPTY,
    "string_too_long": R.TOO_LONG,
    TEXT_TOO_LONG: R.TOO_LONG,
    HIDDEN_CHARACTER: R.HIDDEN_CHARACTER,
}

# Where a field of the entry comes from in what the contributor sent.
_SENT_AS = {"locator": "timestamp"}


def _proposal_field(loc: tuple[int | str, ...]) -> tuple[str, ...]:
    head, *rest = (str(part) for part in loc)
    return (_SENT_AS.get(head, head), *rest)
