# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks of a contribution that read its source, without the database (roadmap S21,
ADR-0034 points 2 to 6, 13 and 14). Shared by the worker, the evaluation, and later S25 and S37.

The worker asks ``needs_tweet`` and ``needs_page`` first: an audio or a video is never
downloaded (point 4), an address of X is never read as a page (point 13), a tweet is read
through oEmbed only (point 14). It reads the tweet or fetches the page, sets the body it
received aside (``ports.snapshots``), then calls ``verify_entry`` with what came back. Nothing
is decided here: ``verify_entry`` gives the findings ``decide_publication`` reads, the trust
tier of the source (its publisher's for a page; for a tweet, identified when an account the
maintainer checked wrote it), and the entry as the checks leave it, which a publication writes.
A transient failure is no finding at all: the worker tries again later (point 3).

Every finding holds a fixed code, never a text of the page, an address or what an exception
said (point 17).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

from pydantic import TypeAdapter, ValidationError

from paroles.domain.contribution import CheckOutcome
from paroles.domain.contribution_entry import MEDIA_KINDS
from paroles.domain.entities import VerificationCheck
from paroles.domain.entry_format import FORMAT_V1, EntryV1, HttpUrlText, stored_entry
from paroles.domain.enums import CheckKind, CheckResult, PublisherKind, SourceKind, TrustTier
from paroles.domain.ids import ContributionId, VerificationCheckId, uuid7
from paroles.domain.publishers import PublisherMatch, RegisteredPublishers
from paroles.domain.quote_match import METHOD_VERSION, Context, PageText, TextMatch, verify_text
from paroles.domain.recordings import is_recording_address
from paroles.domain.x_addresses import (
    is_x_copy,
    is_x_host,
    tweet_address,
    tweet_instant,
    tweet_status_id,
)
from paroles.ports.fetch import X_ADDRESS, FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.page_reader import PageReader
from paroles.ports.snapshots import StagedCopy
from paroles.ports.tweets import Tweet, TweetUnavailable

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
    when it was read.

    ``found_text`` is the page's own characters of words found as they are but held for review
    (S25): the entry keeps the words as they were typed, and a moderator approves these."""

    findings: tuple[Finding, ...]
    trust_tier: TrustTier
    entry: EntryV1
    found_text: str | None = None
    page: PageText | None = None  # the page or the tweet as the text check read it

    @property
    def outcomes(self) -> tuple[CheckOutcome, ...]:
        return tuple(finding.outcome for finding in self.findings)


@dataclass(frozen=True, slots=True)
class TryLater:
    """No decision: the page could not be fetched this time (``code``, a fixed word)."""

    code: str


@dataclass(frozen=True, slots=True)
class XAccounts:
    """A person's accounts on X (ADR-0034 point 15): those the maintainer checked, which alone
    make a tweet the person's, and those Wikidata gives, shown and never trusted."""

    checked: tuple[str, ...] = ()
    wikidata: tuple[str, ...] = ()


NO_X_ACCOUNTS = XAccounts()
# What the worker reads for a tweet: what oEmbed answered, or why it could not be asked.
TweetRead = Tweet | TweetUnavailable | FetchFailure


_VALID = Finding(CheckKind.SCHEMA_VALID, CheckResult.PASS, "valid", {"format": FORMAT_V1})
_NOT_A_TWEET = Finding(CheckKind.SCHEMA_VALID, CheckResult.FAIL, "x_address_not_a_tweet")
_NOT_A_RECORDING = Finding(
    CheckKind.SCHEMA_VALID, CheckResult.FAIL, "recording_address_not_a_recording"
)


def _is_x_address(entry: EntryV1) -> bool:
    """An address of X, or of a known copy of X (ADR-0034 point 13)."""
    host = urlsplit(entry.source.url).hostname
    return host is not None and (is_x_host(host) or is_x_copy(entry.source.url))


def is_media(entry: EntryV1) -> bool:
    """Whether ``entry`` is the words of an audio or a video, which no check reads: a moderator
    listens at its moment (point 4)."""
    return entry.source.kind in MEDIA_KINDS and not _is_x_address(entry)


def _is_recording_as_text(entry: EntryV1) -> bool:
    """The address of a recording sent as a text (S22): never read, whatever its kind says."""
    return entry.source.kind not in MEDIA_KINDS and is_recording_address(entry.source.url)


def needs_page(entry: EntryV1) -> bool:
    """Whether the checks of ``entry`` read its page: never an audio or a video, nor any
    address of X, nor the address of a recording."""
    return (
        not _is_x_address(entry)
        and entry.source.kind not in MEDIA_KINDS
        and not _is_recording_as_text(entry)
    )


def needs_tweet(entry: EntryV1) -> bool:
    """Whether the checks of ``entry`` read a tweet, through oEmbed: the address of a tweet,
    sent as a social post (ADR-0034 points 13 and 14)."""
    return (
        entry.source.kind is SourceKind.SOCIAL_POST
        and tweet_status_id(entry.source.url) is not None
    )


def verify_entry(
    entry: EntryV1,
    fetched: FetchedPage | TweetRead | None,
    *,
    staged: StagedCopy | None,
    reader: PageReader,
    publishers: RegisteredPublishers,
    names: Sequence[str],
    accounts: XAccounts = NO_X_ACCOUNTS,
) -> EntryChecks | TryLater:
    """The checks of ``entry`` on what was read of its source: the page fetched when
    ``needs_page``, what oEmbed answered for the tweet when ``needs_tweet``, else None (nothing
    was read). ``staged`` is the received body once set aside, ``names`` the person's
    attribution names, ``accounts`` the person's accounts on X.

    Raises:
        ValueError: If what was read is not what the checks of this entry read.
    """
    if needs_tweet(entry):
        if fetched is None or isinstance(fetched, FetchedPage):
            raise ValueError("the checks of a tweet read what oEmbed answered")
        return _tweet(
            entry,
            fetched,
            staged=staged,
            reader=reader,
            publishers=publishers,
            names=names,
            accounts=accounts,
        )
    if not needs_page(entry):
        if fetched is not None:
            raise ValueError("no page is read for this entry")
        if _is_x_address(entry):
            return _not_a_tweet(entry)
        if _is_recording_as_text(entry):
            return EntryChecks((_NOT_A_RECORDING,), TrustTier.UNVERIFIED, entry)
        return _media(entry, publishers)
    if fetched is None or isinstance(fetched, Tweet | TweetUnavailable):
        raise ValueError("the checks of this entry need its page")
    if isinstance(fetched, FetchFailure):
        return _not_fetched(entry, fetched)
    return _read(entry, fetched, staged=staged, reader=reader, publishers=publishers, names=names)


def _media(entry: EntryV1, publishers: RegisteredPublishers) -> EntryChecks:
    """An audio or a video is never downloaded: a moderator listens at its moment until the
    transcription comes (point 4), knowing whether a site of the registry publishes it (S22)."""
    media = Finding(CheckKind.ASR_MATCH, CheckResult.NEEDS_REVIEW, "transcription_not_connected")
    publisher = _publisher_finding(publishers.for_url(entry.source.url))
    return EntryChecks((_VALID, media, publisher), TrustTier.UNVERIFIED, entry)


def _not_a_tweet(entry: EntryV1) -> EntryChecks:
    """X is never read as a page; only a tweet's address is accepted, as a social post."""
    return EntryChecks((_NOT_A_TWEET,), TrustTier.UNVERIFIED, entry)


# --- A tweet (ADR-0034 point 14) ----------------------------------------------------------------

# The day oEmbed writes is in a time zone it does not say: within a day of the instant of the id.
_DAY_SLACK = timedelta(days=1)
_UNAVAILABLE = (
    # No author was read: the tweet is nobody's until a moderator looks, whatever the account.
    Finding(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, "tweet_unavailable"),
    Finding(CheckKind.SPEAKER_IDENTITY, CheckResult.NEEDS_REVIEW, "author_not_established"),
)


def _tweet(
    entry: EntryV1,
    read: TweetRead,
    *,
    staged: StagedCopy | None,
    reader: PageReader,
    publishers: RegisteredPublishers,
    names: Sequence[str],
    accounts: XAccounts,
) -> EntryChecks | TryLater:
    status_id = tweet_status_id(entry.source.url)
    if status_id is None:  # needs_tweet said it is one
        raise ValueError("not the address of a tweet")
    if isinstance(read, FetchFailure):
        if read.outcome is FetchOutcome.TRANSIENT:
            return TryLater(read.code)
        asked = Finding(CheckKind.URL_REACHABLE, CheckResult.ERROR, read.code)
        return _unavailable(entry, status_id, asked)
    if isinstance(read, TweetUnavailable):
        result = CheckResult.FAIL if read.code == "not_found" else CheckResult.ERROR
        return _unavailable(
            entry, status_id, Finding(CheckKind.URL_REACHABLE, result, f"tweet_{read.code}")
        )
    if read.status_id != status_id:
        raise ValueError("oEmbed answered for another tweet")
    speaker = _speaker(read, accounts)
    words = reader.read_tweet(read.html)
    text = match_quote(
        entry.text,
        words,
        context=Context.AUTHOR_TEXT,
        publisher_kind=None,
        names=names,
    )
    # A tweet always shows its words: none read (a picture, a video) is for a moderator, never
    # published unverifiable with the words as they were typed.
    result = CheckResult.NEEDS_REVIEW if text.result is CheckResult.ERROR else text.result
    # The address names the author only once the tweet is the person's: a held tweet keeps none.
    url = tweet_address(
        status_id, author=read.author if speaker.result is CheckResult.PASS else None
    )
    match = publishers.for_url(url)
    findings = (
        _VALID,
        _day_finding(read),
        Finding(
            CheckKind.TEXT_MATCH,
            result,
            text.code,
            _text_details(text, reader),
        ),
        speaker,
        _publisher_finding(match),
        (
            Finding(CheckKind.ARCHIVE_CREATED, CheckResult.PASS, "staged")
            if staged is not None
            else Finding(CheckKind.ARCHIVE_CREATED, CheckResult.ERROR, "not_staged")
        ),
    )
    data = _as_tweet(entry, status_id, url)
    if text.result is CheckResult.PASS and text.text:
        data["text"] = text.text  # the tweet's own characters, never the contributor's typing
    if read.day is not None:
        data["spoken_at"] = read.day.isoformat()
    if match is not None and match.over_https:
        data["source"]["publisher_domain"] = match.publisher.domain
    data["provenance"]["retrieved_at"] = read.read_at.isoformat()
    # Identified by the account the maintainer checked, never by the platform (point 14).
    tier = (
        TrustTier.IDENTIFIED_MEDIA if speaker.result is CheckResult.PASS else TrustTier.UNVERIFIED
    )
    return EntryChecks(findings, tier, stored_entry(data), _held_text(text), words)


def _as_tweet(entry: EntryV1, status_id: str, url: str) -> dict[str, Any]:
    """The entry as a tweet's: its address and its id, no day nor title but the tweet's."""
    data = entry.to_json_dict()
    data.pop("spoken_at", None)
    source = data["source"]
    source["url"] = url
    source["external_id"] = status_id
    for read_from_the_tweet in ("title", "published_at", "publisher_domain"):
        source.pop(read_from_the_tweet, None)
    return data


def _unavailable(entry: EntryV1, status_id: str, asked: Finding) -> EntryChecks:
    """X shows no tweet, or could not be asked: a moderator looks, whatever the account; the
    entry keeps the address without an author (https://x.com/i/web/status/<id>)."""
    data = _as_tweet(entry, status_id, tweet_address(status_id))
    return EntryChecks((_VALID, asked, *_UNAVAILABLE), TrustTier.UNVERIFIED, stored_entry(data))


def _speaker(tweet: Tweet, accounts: XAccounts) -> Finding:
    """Who wrote the tweet: only an account the maintainer checked makes it the person's; a
    retweet, an account only Wikidata gives, another account: a moderator looks."""
    author = tweet.author.casefold()
    if tweet.is_retweet:
        return Finding(CheckKind.SPEAKER_IDENTITY, CheckResult.NEEDS_REVIEW, "retweet")
    if author in {handle.casefold() for handle in accounts.checked}:
        return Finding(CheckKind.SPEAKER_IDENTITY, CheckResult.PASS, "checked_account")
    if author in {handle.casefold() for handle in accounts.wikidata}:
        return Finding(CheckKind.SPEAKER_IDENTITY, CheckResult.NEEDS_REVIEW, "wikidata_account")
    return Finding(CheckKind.SPEAKER_IDENTITY, CheckResult.NEEDS_REVIEW, "other_account")


def _day_finding(tweet: Tweet) -> Finding:
    """What oEmbed answered: the tweet, under the day it writes, within a day of the instant its
    id tells (an id from before 2010 tells none)."""
    if tweet.day is None:
        return Finding(CheckKind.URL_REACHABLE, CheckResult.NEEDS_REVIEW, "tweet_day_unread")
    made = tweet_instant(tweet.status_id)
    if made is not None and abs(tweet.day - made.date()) > _DAY_SLACK:
        return Finding(CheckKind.URL_REACHABLE, CheckResult.NEEDS_REVIEW, "tweet_day_disagrees")
    return Finding(CheckKind.URL_REACHABLE, CheckResult.PASS, "reachable")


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
            _text_details(text, reader),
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
    return EntryChecks(findings, tier, stored_entry(data), _held_text(text), page)


def _text_details(text: TextMatch, reader: PageReader) -> dict[str, str | tuple[str, ...]]:
    """The method and the reader of the words' check, and the other reasons it holds them."""
    details: dict[str, str | tuple[str, ...]] = {"method": METHOD_VERSION, "reader": reader.version}
    if text.also:
        details["also"] = text.also
    return details


def _held_text(text: TextMatch) -> str | None:
    """The page's own characters of words found but held for review, else None."""
    return text.text if text.result is CheckResult.NEEDS_REVIEW else None
