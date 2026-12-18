# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks of a contribution that read its source, without the database (roadmap S21,
ADR-0034 points 2 to 6 and 13). Shared by the worker, the evaluation, and later S25 and S37.

The worker asks ``needs_page`` first: an audio or a video is never downloaded (point 4), an
address of X is never read as a page (point 13). It fetches the page, sets the body it received
aside (``ports.snapshots``), then calls ``verify_entry`` with what came back. Nothing is decided
here: ``verify_entry`` gives the findings ``decide_publication`` reads, the trust tier of the
page's publisher, and the entry as the checks leave it, which a publication writes. A transient
failure is no finding at all: the worker tries again later (point 3).

Every finding holds a fixed code, never a text of the page, an address or what an exception
said (point 17).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from urllib.parse import urlsplit

from pydantic import TypeAdapter, ValidationError

from paroles.domain.contribution import CheckOutcome
from paroles.domain.contribution_entry import MEDIA_KINDS
from paroles.domain.entities import VerificationCheck
from paroles.domain.entry_format import FORMAT_V1, EntryV1, HttpUrlText
from paroles.domain.enums import CheckKind, CheckResult, PublisherKind, SourceKind, TrustTier
from paroles.domain.ids import ContributionId, VerificationCheckId, uuid7
from paroles.domain.publishers import PublisherMatch, RegisteredPublishers
from paroles.domain.quote_match import METHOD_VERSION, Context, PageText, TextMatch, verify_text
from paroles.domain.x_addresses import is_x_copy, is_x_host, tweet_status_id
from paroles.ports.fetch import X_ADDRESS, FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.page_reader import PageReader
from paroles.ports.snapshots import StagedCopy

VERIFIER_ENGINE = "paroles-verifier"

# A page the reader could not read in time (ADR-0034 point 3): an error, so unverifiable.
UNREAD = TextMatch(result=CheckResult.ERROR, code="extraction_timeout")


def match_quote(
    quote: str,
    page: PageText | None,
    *,
    context: Context,
    publisher_kind: PublisherKind | None,
    names: Sequence[str],
) -> TextMatch:
    """The text check of ``quote`` on what was read of a page (None: not read in time). The
    evaluation measures this very path."""
    if page is None:
        return UNREAD
    return verify_text(quote, page, context=context, publisher_kind=publisher_kind, names=names)


@dataclass(frozen=True, slots=True)
class Finding:
    """What one check found: a fixed ``code``, and other fixed words or ids in ``extra``."""

    kind: CheckKind
    result: CheckResult
    code: str
    extra: Mapping[str, str | tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "extra", MappingProxyType(dict(self.extra)))

    @property
    def outcome(self) -> CheckOutcome:
        return CheckOutcome(self.kind, self.result)

    @property
    def details(self) -> dict[str, str | list[str]]:
        extra = {
            key: value if isinstance(value, str) else list(value)
            for key, value in self.extra.items()
        }
        return {"code": self.code, **extra}

    def check(
        self, contribution_id: ContributionId, *, engine_version: str, created_at: datetime
    ) -> VerificationCheck:
        """The check the decision stores for this finding, signed by the verifier."""
        return VerificationCheck(
            id=VerificationCheckId(uuid7()),
            contribution_id=contribution_id,
            kind=self.kind,
            result=self.result,
            engine=VERIFIER_ENGINE,
            engine_version=engine_version,
            created_at=created_at,
            details=self.details,
        )


@dataclass(frozen=True, slots=True)
class EntryChecks:
    """The findings of the outside work, the trust tier of the page's publisher (unverified
    when there is none, or over plain http), and the entry a publication writes: the page's own
    words when they were found there, its final address, its title and its registered publisher
    when it was read."""

    findings: tuple[Finding, ...]
    trust_tier: TrustTier
    entry: EntryV1

    @property
    def outcomes(self) -> tuple[CheckOutcome, ...]:
        return tuple(finding.outcome for finding in self.findings)


@dataclass(frozen=True, slots=True)
class TryLater:
    """No decision: the page could not be fetched this time (``code``, a fixed word)."""

    code: str


_VALID = Finding(CheckKind.SCHEMA_VALID, CheckResult.PASS, "valid", {"format": FORMAT_V1})
_NOT_A_TWEET = Finding(CheckKind.SCHEMA_VALID, CheckResult.FAIL, "x_address_not_a_tweet")


def _is_x_address(entry: EntryV1) -> bool:
    """An address of X, or of a known copy of X (ADR-0034 point 13)."""
    host = urlsplit(entry.source.url).hostname
    return host is not None and (is_x_host(host) or is_x_copy(entry.source.url))


def needs_page(entry: EntryV1) -> bool:
    """Whether the checks of ``entry`` read its page: never an audio or a video, nor any
    address of X."""
    return not _is_x_address(entry) and entry.source.kind not in MEDIA_KINDS


def verify_entry(
    entry: EntryV1,
    fetched: FetchedPage | FetchFailure | None,
    *,
    staged: StagedCopy | None,
    reader: PageReader,
    publishers: RegisteredPublishers,
    names: Sequence[str],
) -> EntryChecks | TryLater:
    """The checks of ``entry`` on what the fetch of its page gave (None when ``needs_page`` is
    false: nothing was fetched). ``staged`` is the received body once set aside, ``names`` the
    person's attribution names.

    Raises:
        ValueError: If a page is given where none is read, or none where one is.
    """
    if not needs_page(entry):
        if fetched is not None:
            raise ValueError("no page is read for this entry")
        return _x_address(entry) if _is_x_address(entry) else _media(entry)
    if fetched is None:
        raise ValueError("the checks of this entry need its page")
    if isinstance(fetched, FetchFailure):
        return _not_fetched(entry, fetched)
    return _read(entry, fetched, staged=staged, reader=reader, publishers=publishers, names=names)


def _media(entry: EntryV1) -> EntryChecks:
    """An audio or a video is never downloaded: a moderator listens at its moment until the
    transcription comes (point 4)."""
    media = Finding(CheckKind.ASR_MATCH, CheckResult.NEEDS_REVIEW, "transcription_not_connected")
    return EntryChecks((_VALID, media), TrustTier.UNVERIFIED, entry)


def _x_address(entry: EntryV1) -> EntryChecks:
    """X is never read as a page; only a tweet's address is accepted, as a social post. Its
    reader (oEmbed) comes in part e: until then a moderator checks who wrote it."""
    is_tweet = tweet_status_id(entry.source.url) is not None
    if not is_tweet or entry.source.kind is not SourceKind.SOCIAL_POST:
        return EntryChecks((_NOT_A_TWEET,), TrustTier.UNVERIFIED, entry)
    author = Finding(
        CheckKind.SPEAKER_IDENTITY, CheckResult.NEEDS_REVIEW, "tweet_reader_not_connected"
    )
    return EntryChecks((_VALID, author), TrustTier.UNVERIFIED, entry)


def _not_fetched(entry: EntryV1, failure: FetchFailure) -> EntryChecks | TryLater:
    if failure.outcome is FetchOutcome.TRANSIENT:
        return TryLater(failure.code)
    if failure.outcome is FetchOutcome.NOT_FOUND:
        # A page that does not exist proves nothing either way: a moderator looks (point 3).
        gone = Finding(CheckKind.URL_REACHABLE, CheckResult.FAIL, failure.code)
        words = Finding(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, "page_not_found")
        return EntryChecks((_VALID, gone, words), TrustTier.UNVERIFIED, entry)
    refused = Finding(CheckKind.URL_REACHABLE, CheckResult.ERROR, failure.code)
    if failure.code == X_ADDRESS:
        # A redirection led to X (the address sent never is X's, ``needs_page``): no tweet's
        # address, refused as t.co is (points 13 and 14), never published unverifiable with the
        # words as they were typed.
        return EntryChecks((_NOT_A_TWEET, refused), TrustTier.UNVERIFIED, entry)
    return EntryChecks((_VALID, refused), TrustTier.UNVERIFIED, entry)


_KEPT_URL = TypeAdapter(HttpUrlText)


def _keeps(url: str) -> bool:
    """Whether the entry format keeps ``url`` as a source's address (its length, its shape)."""
    try:
        _KEPT_URL.validate_python(url)
    except ValidationError:
        return False
    return True


def _publisher_finding(match: PublisherMatch | None) -> Finding:
    if match is None:
        return Finding(CheckKind.PUBLISHER_ALLOWLIST, CheckResult.FAIL, "unknown_publisher")
    if not match.over_https:
        return Finding(CheckKind.PUBLISHER_ALLOWLIST, CheckResult.FAIL, "plain_http")
    return Finding(CheckKind.PUBLISHER_ALLOWLIST, CheckResult.PASS, "registered")


def _read(
    entry: EntryV1,
    fetched: FetchedPage,
    *,
    staged: StagedCopy | None,
    reader: PageReader,
    publishers: RegisteredPublishers,
    names: Sequence[str],
) -> EntryChecks:
    if not _keeps(fetched.final_url):
        # The page ended at an address no source can keep: an error, decided at once (point 3).
        unkept = Finding(CheckKind.URL_REACHABLE, CheckResult.ERROR, "unsupported_address")
        return EntryChecks((_VALID, unkept), TrustTier.UNVERIFIED, entry)
    match = publishers.for_url(fetched.final_url)
    trusted = match is not None and match.over_https
    page = reader.read_page(fetched.text)
    text = match_quote(
        entry.text,
        page,
        context=Context.PAGE,
        publisher_kind=match.publisher.kind if match is not None and trusted else None,
        names=names,
    )
    findings = (
        _VALID,
        Finding(CheckKind.URL_REACHABLE, CheckResult.PASS, "reachable"),
        Finding(
            CheckKind.TEXT_MATCH,
            text.result,
            text.code,
            {"method": METHOD_VERSION, "reader": reader.version},
        ),
        _publisher_finding(match),
        (
            Finding(CheckKind.ARCHIVE_CREATED, CheckResult.PASS, "staged")
            if staged is not None
            else Finding(CheckKind.ARCHIVE_CREATED, CheckResult.ERROR, "not_staged")
        ),
    )
    data = entry.to_json_dict()
    if text.result is CheckResult.PASS and text.text:
        data["text"] = text.text  # the page's own characters, never the contributor's typing
    source = data["source"]
    source["url"] = fetched.final_url
    if page is not None and page.title is not None:
        source["title"] = page.title
    if match is not None and trusted:
        source["publisher_domain"] = match.publisher.domain
    else:
        source.pop("publisher_domain", None)
    data["provenance"]["retrieved_at"] = fetched.fetched_at.isoformat()
    tier = match.trust_tier if match is not None else TrustTier.UNVERIFIED
    return EntryChecks(findings, tier, EntryV1.model_validate(data))
