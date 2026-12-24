# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks of a contribution that read its source, without the database (roadmap S21,
ADR-0034 points 2 to 6, 13 and 14). Fictional persons, sites, pages, tweets and handles; no
network."""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import pytest

from paroles.application.verify_entry import (
    VERIFIER_ENGINE,
    EntryChecks,
    Finding,
    TryLater,
    TweetRead,
    XAccounts,
    needs_page,
    needs_tweet,
    verify_entry,
)
from paroles.domain.contribution import decide_publication
from paroles.domain.contributor_tier import ContributorTier
from paroles.domain.entry_format import FORMAT_V1, EntryV1
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionStatus,
    DataLayer,
    PublisherKind,
    TrustTier,
    VerificationLevel,
)
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.public_checks import PUBLIC_CODES
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.quote_match import METHOD_VERSION, PageText, Paragraph
from paroles.domain.registry import RegistryPublisher
from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.snapshots import StagedCopy
from paroles.ports.tweets import Tweet, TweetUnavailable

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
NAMES = ("Camille Fictive", "C. Fictive")
QUOTE = "Nous ouvrirons douze classes l'an prochain dans le canton."
# The page writes it with its own apostrophe: the page's characters are the ones kept.
PAGE_WORDS = "Nous ouvrirons douze classes l’an prochain dans le canton."
FILLER = tuple(
    Paragraph(
        f"Le conseil régional a examiné le budget des lycées pendant toute la matinée, "
        f"chapitre après chapitre, sans incident notable, paragraphe {n}."
    )
    for n in range(1, 10)
)
ARTICLE = PageText(
    paragraphs=(Paragraph(f"La présidente a tranché. « {PAGE_WORDS} » Elle est partie."), *FILLER),
    full_text="tout ce que voit un lecteur",
    title="Lycées : douze classes de plus",
)
WITHOUT_THE_QUOTE = PageText(paragraphs=FILLER, full_text="", title="Autre article")
# An official record: every word is the speaker's, no quotation marks needed.
RECORD = PageText(paragraphs=(Paragraph(f"Mme Camille Fictive. {PAGE_WORDS}"), *FILLER))

MEDIA = RegistryPublisher(
    domain="journal-fictif.example",
    name="Journal fictif",
    kind=PublisherKind.MEDIA,
    trust_tier=TrustTier.IDENTIFIED_MEDIA,
)
MINISTRY = RegistryPublisher(
    domain="ministere-fictif.example",
    name="Ministère fictif",
    kind=PublisherKind.OFFICIAL,
    trust_tier=TrustTier.OFFICIAL,
)
PUBLISHERS = RegisteredPublishers((MEDIA, MINISTRY))
ARTICLE_URL = "https://www.journal-fictif.example/politique/lycees-douze-classes"
STAGED = StagedCopy(storage_key="staging/contribution-1.gz", sha256="0" * 64)


# The words of a tweet as the reader of tweets gives them, without a quotation mark.
TWEET_WORDS = PageText(paragraphs=(Paragraph(PAGE_WORDS),))


@dataclass
class FakeReader:
    """Gives the page or the tweet it was set up with; remembers what it was asked to read."""

    page: PageText | None = ARTICLE
    tweet: PageText = TWEET_WORDS
    read: list[str] = field(default_factory=list)

    @property
    def version(self) -> str:
        return "fake-reader/1"

    def read_page(self, html: str) -> PageText | None:
        self.read.append(html)
        return self.page

    def read_tweet(self, html: str) -> PageText:
        self.read.append(html)
        return self.tweet


def entry(**overrides: Any) -> EntryV1:
    source = {"url": ARTICLE_URL, "kind": "press_article", "license": "all-rights-reserved"}
    data: dict[str, Any] = {
        "format": FORMAT_V1,
        "person": {"wikidata_qid": "Q999999901"},
        "text": QUOTE,
        "language": "fr",
        "source": source | overrides.pop("source", {}),
        "attribution": {"method": "manual"},
        "provenance": {
            "adapter": "contribution",
            "adapter_version": "1",
            "retrieved_at": "2026-12-16T09:00:00+00:00",
        },
    }
    return EntryV1.model_validate(data | overrides)


def fetched(url: str = ARTICLE_URL) -> FetchedPage:
    html = "<html><body>la page reçue</body></html>"
    return FetchedPage(
        final_url=url,
        status=200,
        content_type="text/html",
        text=html,
        body=html.encode(),
        fetched_at=NOW,
    )


def check(
    proposed: EntryV1,
    received: FetchedPage | FetchFailure | None,
    *,
    reader: FakeReader | None = None,
    staged: StagedCopy | None = STAGED,
) -> EntryChecks:
    result = verify_entry(
        proposed,
        received,
        staged=staged,
        reader=reader or FakeReader(),
        publishers=PUBLISHERS,
        names=NAMES,
    )
    assert isinstance(result, EntryChecks)
    return result


def found(checks: EntryChecks) -> dict[CheckKind, tuple[CheckResult, str]]:
    return {finding.kind: (finding.result, finding.code) for finding in checks.findings}


def decided(checks: EntryChecks, tier: ContributorTier) -> tuple[ContributionStatus, Any]:
    decision = decide_publication(
        DataLayer.COMMUNITY, checks.trust_tier, checks.outcomes, contributor_tier=tier
    )
    return decision.status, decision.verification_level


PASS, FAIL, REVIEW, ERROR = (
    CheckResult.PASS,
    CheckResult.FAIL,
    CheckResult.NEEDS_REVIEW,
    CheckResult.ERROR,
)


def test_a_quote_found_on_a_registered_site_passes_and_keeps_the_pages_words() -> None:
    reader = FakeReader()
    checks = check(entry(), fetched(), reader=reader)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (PASS, "valid"),
        CheckKind.URL_REACHABLE: (PASS, "reachable"),
        CheckKind.TEXT_MATCH: (PASS, "verbatim"),
        CheckKind.PUBLISHER_ALLOWLIST: (PASS, "registered"),
        CheckKind.ARCHIVE_CREATED: (PASS, "staged"),
    }
    assert reader.read == [fetched().text]
    assert checks.trust_tier is TrustTier.IDENTIFIED_MEDIA
    # What a publication writes: the page's own characters, its address, title and publisher.
    written = checks.entry
    assert written.text == PAGE_WORDS
    assert written.source.url == ARTICLE_URL
    assert written.source.title == "Lycées : douze classes de plus"
    assert written.source.publisher_domain == "journal-fictif.example"
    assert written.provenance.retrieved_at == NOW
    assert (written.person, written.language, written.source.kind) == (
        entry().person,
        "fr",
        entry().source.kind,
    )
    for tier in ContributorTier:
        assert decided(checks, tier) == (
            ContributionStatus.PUBLISHED,
            VerificationLevel.AUTO_VERIFIED,
        )


def test_the_text_check_names_its_method_and_its_reader() -> None:
    (text,) = [f for f in check(entry(), fetched()).findings if f.kind is CheckKind.TEXT_MATCH]

    assert text.details == {"code": "verbatim", "method": METHOD_VERSION, "reader": "fake-reader/1"}


def test_a_text_check_held_for_several_reasons_names_every_one() -> None:
    cut = PageText(
        paragraphs=(
            Paragraph("La présidente a tranché. Nous ouvrirons […] douze classes."),
            *FILLER,
        )
    )
    checks = check(entry(text="Nous ouvrirons douze classes."), fetched(), reader=FakeReader(cut))

    (text,) = [f for f in checks.findings if f.kind is CheckKind.TEXT_MATCH]
    assert text.details == {
        "code": "elided",
        "also": ["outside_quotation_marks"],
        "method": METHOD_VERSION,
        "reader": "fake-reader/1",
    }


def test_a_quote_found_on_an_unknown_site_has_no_publisher() -> None:
    url = "https://blog-fictif.example/billet"
    checks = check(entry(source={"url": url}), fetched(url))

    assert found(checks)[CheckKind.PUBLISHER_ALLOWLIST] == (FAIL, "unknown_publisher")
    assert checks.trust_tier is TrustTier.UNVERIFIED
    assert checks.entry.source.publisher_domain is None
    assert decided(checks, ContributorTier.NEW) == (
        ContributionStatus.PUBLISHED,
        VerificationLevel.QUOTE_FOUND_UNRATED_SOURCE,
    )


def test_the_publisher_and_the_address_come_from_the_final_page() -> None:
    submitted = "http://journal-fictif.example/l/42"
    checks = check(entry(source={"url": submitted}), fetched(ARTICLE_URL))

    assert found(checks)[CheckKind.PUBLISHER_ALLOWLIST] == (PASS, "registered")
    assert checks.entry.source.url == ARTICLE_URL


def test_a_page_read_over_plain_http_gets_no_trust_and_no_waiver_of_quotation_marks() -> None:
    https = "https://ministere-fictif.example/discours/7"
    http = "http://ministere-fictif.example/discours/7"
    reader = FakeReader(RECORD)

    secure = check(entry(source={"url": https}), fetched(https), reader=reader)
    plain = check(entry(source={"url": http}), fetched(http), reader=reader)

    assert found(secure)[CheckKind.TEXT_MATCH] == (PASS, "verbatim")
    assert secure.trust_tier is TrustTier.OFFICIAL
    assert found(plain)[CheckKind.PUBLISHER_ALLOWLIST] == (FAIL, "plain_http")
    assert found(plain)[CheckKind.TEXT_MATCH] == (REVIEW, "outside_quotation_marks")
    assert plain.trust_tier is TrustTier.UNVERIFIED
    assert plain.entry.source.publisher_domain is None


# S25-a7: words found on the page but held for review: the entry keeps the words as they were
# typed (the worker locks and compares duplicates on them); the page's own characters go beside
# it, for a moderator to approve those. A published or contradicted entry carries none.
def test_a_held_entry_carries_the_pages_words_beside_the_entry_as_typed() -> None:
    http = "http://ministere-fictif.example/discours/7"
    held = check(entry(source={"url": http}), fetched(http), reader=FakeReader(RECORD))
    published = check(entry(), fetched())
    contradicted = check(entry(), fetched(), reader=FakeReader(WITHOUT_THE_QUOTE))

    assert found(held)[CheckKind.TEXT_MATCH] == (REVIEW, "outside_quotation_marks")
    assert (held.entry.text, held.found_text) == (QUOTE, PAGE_WORDS)
    assert (published.entry.text, published.found_text) == (PAGE_WORDS, None)
    assert (contradicted.entry.text, contradicted.found_text) == (QUOTE, None)


def test_a_quote_absent_from_a_page_read_in_full_is_contradicted_and_never_public() -> None:
    checks = check(entry(), fetched(), reader=FakeReader(WITHOUT_THE_QUOTE))

    assert found(checks)[CheckKind.TEXT_MATCH] == (FAIL, "not_found")
    for tier in ContributorTier:
        status, _ = decided(checks, tier)
        assert status is ContributionStatus.AWAITING_REVIEW
    # Nothing of the contributor's typing is taken for the page's.
    assert checks.entry.text == QUOTE


def test_a_page_gone_is_a_failed_link_and_its_words_wait_for_review() -> None:
    checks = check(entry(), FetchFailure(FetchOutcome.NOT_FOUND, "not_found"), staged=None)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (PASS, "valid"),
        CheckKind.URL_REACHABLE: (FAIL, "not_found"),
        CheckKind.TEXT_MATCH: (REVIEW, "page_not_found"),
    }
    for tier in ContributorTier:
        assert decided(checks, tier)[0] is ContributionStatus.AWAITING_REVIEW


@pytest.mark.parametrize(
    "code",
    [
        "forbidden",
        "robots_disallow",
        "redirected_elsewhere",
        "not_text",
        "too_large",
        "http_status",
        "private_address",
    ],
)
def test_a_page_that_cannot_be_read_leaves_the_quote_unverifiable(code: str) -> None:
    reader = FakeReader()
    checks = check(entry(), FetchFailure(FetchOutcome.REFUSED, code), reader=reader, staged=None)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (PASS, "valid"),
        CheckKind.URL_REACHABLE: (ERROR, code),
    }
    assert reader.read == []
    assert decided(checks, ContributorTier.NEW) == (
        ContributionStatus.AWAITING_REVIEW,
        VerificationLevel.PENDING,
    )
    assert decided(checks, ContributorTier.REGULAR) == (
        ContributionStatus.PUBLISHED,
        VerificationLevel.UNVERIFIABLE,
    )


# ADR-0030, ADR-0034 points 13 and 14: an address of another site whose redirection leads to X
# (the fetcher stops there) is no tweet's address: refused as t.co is, whatever the account,
# never published unverifiable with the words as typed.
def test_an_address_that_leads_to_x_is_refused() -> None:
    reader = FakeReader()
    checks = check(
        entry(), FetchFailure(FetchOutcome.REFUSED, "x_address"), reader=reader, staged=None
    )

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (FAIL, "x_address_not_a_tweet"),
        CheckKind.URL_REACHABLE: (ERROR, "x_address"),
    }
    assert reader.read == []
    for tier in ContributorTier:
        assert decided(checks, tier)[0] is ContributionStatus.AUTO_REJECTED


# ADR-0034 point 3: a page that ends at an address the entry format cannot keep (longer than its
# 2048 characters) is an error of its check, decided at once: never an exception the worker
# would take for a failed attempt and fetch again, hours later, with the same result.
def test_a_final_address_the_format_cannot_keep_is_an_error_not_a_retry() -> None:
    reader = FakeReader()

    checks = check(entry(), fetched(f"{ARTICLE_URL}?ref={'a' * 2100}"), reader=reader)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (PASS, "valid"),
        CheckKind.URL_REACHABLE: (ERROR, "unsupported_address"),
    }
    assert reader.read == []
    assert checks.entry == entry()
    assert decided(checks, ContributorTier.NEW)[0] is ContributionStatus.AWAITING_REVIEW


def test_a_reading_that_takes_too_long_leaves_the_quote_unverifiable() -> None:
    checks = check(entry(), fetched(), reader=FakeReader(page=None))

    assert found(checks)[CheckKind.URL_REACHABLE] == (PASS, "reachable")
    assert found(checks)[CheckKind.TEXT_MATCH] == (ERROR, "extraction_timeout")
    assert decided(checks, ContributorTier.REGULAR) == (
        ContributionStatus.PUBLISHED,
        VerificationLevel.UNVERIFIABLE,
    )


@pytest.mark.parametrize("code", ["timeout", "unreachable", "dns_failure", "http_503"])
def test_a_transient_failure_is_no_decision(code: str) -> None:
    result = verify_entry(
        entry(),
        FetchFailure(FetchOutcome.TRANSIENT, code),
        staged=None,
        reader=FakeReader(),
        publishers=PUBLISHERS,
        names=NAMES,
    )

    assert result == TryLater(code)


def test_a_page_received_but_not_staged_has_no_archive() -> None:
    checks = check(entry(), fetched(), staged=None)

    assert found(checks)[CheckKind.ARCHIVE_CREATED] == (ERROR, "not_staged")
    assert decided(checks, ContributorTier.NEW) == (
        ContributionStatus.PUBLISHED,
        VerificationLevel.QUOTE_FOUND_UNRATED_SOURCE,
    )


@pytest.mark.parametrize("kind", ["audio", "video"])
def test_an_audio_or_a_video_is_never_read_and_waits_for_review(kind: str) -> None:
    proposed = entry(
        source={"kind": kind, "url": "https://radio-fictive.example/emission/3"},
        locator={"start_ms": 1000, "end_ms": 9000},
    )
    reader = FakeReader()

    assert needs_page(proposed) is False
    checks = check(proposed, None, reader=reader, staged=None)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (PASS, "valid"),
        CheckKind.ASR_MATCH: (REVIEW, "transcription_not_connected"),
        CheckKind.PUBLISHER_ALLOWLIST: (FAIL, "unknown_publisher"),
    }
    assert reader.read == []
    for tier in ContributorTier:
        assert decided(checks, tier)[0] is ContributionStatus.AWAITING_REVIEW


# S22 (the allowlist of recordings): the moderator who listens sees whether the recording is
# published by a site of the registry; a video host is none, whoever posted the video. It waits
# for a moderator all the same.
@pytest.mark.parametrize(
    ("url", "publisher"),
    [
        ("https://www.ministere-fictif.example/videos/discours-3", (PASS, "registered")),
        ("http://www.ministere-fictif.example/videos/discours-3", (FAIL, "plain_http")),
        ("https://www.youtube.com/watch?v=VideoFictiv1", (FAIL, "unknown_publisher")),
    ],
)
def test_an_audio_or_a_video_says_whether_its_publisher_is_registered(
    url: str, publisher: tuple[CheckResult, str]
) -> None:
    proposed = entry(
        source={"kind": "video", "url": url}, locator={"start_ms": 65_000, "end_ms": 90_000}
    )

    checks = check(proposed, None, staged=None)

    assert found(checks)[CheckKind.PUBLISHER_ALLOWLIST] == publisher
    assert found(checks)[CheckKind.ASR_MATCH] == (REVIEW, "transcription_not_connected")
    for tier in ContributorTier:
        assert decided(checks, tier)[0] is ContributionStatus.AWAITING_REVIEW


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("https://x.com/compte_fictif", "social_post"),
        ("https://t.co/AbCdEf1234", "press_article"),
        ("https://twitter.com/search?q=budget", "social_post"),
        # A tweet is a social post, never an article of a press site.
        ("https://x.com/compte_fictif/status/1890000000000000001", "press_article"),
        # A copy of X, sent before S21 refused them at submission: X too, never read.
        ("https://nitter.net/compte_fictif/status/1890000000000000001", "social_post"),
    ],
)
def test_an_x_address_that_is_not_a_tweet_is_refused_without_a_request(url: str, kind: str) -> None:
    proposed = entry(source={"url": url, "kind": kind})

    assert needs_page(proposed) is False
    checks = check(proposed, None, staged=None)

    assert found(checks) == {CheckKind.SCHEMA_VALID: (FAIL, "x_address_not_a_tweet")}
    assert decided(checks, ContributorTier.REGULAR)[0] is ContributionStatus.AUTO_REJECTED


# S22 (ADR-0031): the server never reads a recording, even one sent as a text before the form
# refused it (or by any other way): its page holds no words a check could find.
@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("https://www.youtube.com/watch?v=VideoFictiv1", "press_article"),
        ("https://youtu.be/VideoFictiv1", "speech_text"),
        ("https://videos.assemblee-nationale.fr/video.99999999_fictive", "parliament_record"),
        ("https://soundcloud.com/emission-fictive/episode-12", "social_post"),
    ],
)
def test_a_recording_address_sent_as_a_text_is_never_read_and_refused(url: str, kind: str) -> None:
    proposed = entry(source={"url": url, "kind": kind})
    reader = FakeReader()

    assert needs_page(proposed) is False
    checks = check(proposed, None, reader=reader, staged=None)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (FAIL, "recording_address_not_a_recording"),
    }
    assert reader.read == []
    assert decided(checks, ContributorTier.REGULAR)[0] is ContributionStatus.AUTO_REJECTED


TWEET_ID = "1890000000000000001"  # an invented id: its instant is 2025-02-13 (UTC)
TWEET_URL = f"https://x.com/compte_fictif/status/{TWEET_ID}"
EMBED = "<blockquote class='twitter-tweet'><p>les mots</p></blockquote>"


def tweet(*, author: str = "compte_fictif", **fields: Any) -> Tweet:
    """A fictional tweet as the oEmbed reader gives it."""
    values: dict[str, Any] = {
        "status_id": TWEET_ID,
        "author": author,
        "html": EMBED,
        "day": date(2025, 2, 13),
        "language": "fr",
        "is_retweet": False,
        "answer": b'{"html": "..."}',
        "read_at": NOW,
    }
    return Tweet(**(values | fields))


def tweet_entry() -> EntryV1:
    return entry(source={"url": TWEET_URL, "kind": "social_post"})


def check_tweet(
    read: TweetRead, *, accounts: XAccounts, reader: FakeReader | None = None
) -> EntryChecks:
    result = verify_entry(
        tweet_entry(),
        read,
        staged=STAGED,
        reader=reader or FakeReader(),
        publishers=PUBLISHERS,
        names=NAMES,
        accounts=accounts,
    )
    assert isinstance(result, EntryChecks)
    return result


CHECKED = XAccounts(checked=("Compte_Fictif",), wikidata=("ancien_compte",))


# ADR-0034 point 14: a tweet is read through oEmbed, never as a page: its checks need what
# oEmbed answered, never a page, never nothing.
def test_a_tweet_is_read_through_oembed_and_never_as_a_page() -> None:
    proposed = tweet_entry()

    assert needs_tweet(proposed) is True
    assert needs_page(proposed) is False
    assert needs_tweet(entry()) is False
    for wrong in (None, fetched()):
        with pytest.raises(ValueError, match="oEmbed"):
            verify_entry(
                proposed,
                wrong,
                staged=None,
                reader=FakeReader(),
                publishers=PUBLISHERS,
                names=NAMES,
            )
    with pytest.raises(ValueError, match="page"):
        verify_entry(
            entry(), tweet(), staged=None, reader=FakeReader(), publishers=PUBLISHERS, names=NAMES
        )


# ADR-0034 point 14: the words of a tweet of a checked account are compared with the tweet's own
# text, without a rule of quotation marks; its day is the one oEmbed writes, its address names
# its author, its id is the source's; the account makes it identified.
def test_a_tweet_of_a_checked_account_keeps_its_words_day_address_and_id() -> None:
    reader = FakeReader()
    checks = check_tweet(tweet(), accounts=CHECKED, reader=reader)

    assert found(checks) == {
        CheckKind.SCHEMA_VALID: (PASS, "valid"),
        CheckKind.URL_REACHABLE: (PASS, "reachable"),
        CheckKind.TEXT_MATCH: (PASS, "verbatim"),
        CheckKind.SPEAKER_IDENTITY: (PASS, "checked_account"),
        CheckKind.PUBLISHER_ALLOWLIST: (FAIL, "unknown_publisher"),  # no x.com here
        CheckKind.ARCHIVE_CREATED: (PASS, "staged"),
    }
    assert reader.read == [EMBED]
    assert checks.trust_tier is TrustTier.IDENTIFIED_MEDIA
    written = checks.entry
    assert written.text == PAGE_WORDS
    assert written.spoken_at is not None
    assert (written.spoken_at.day, written.spoken_at.precision.value) == (date(2025, 2, 13), "day")
    assert (written.source.url, written.source.external_id) == (TWEET_URL, TWEET_ID)
    assert written.provenance.retrieved_at == NOW


# ADR-0034 point 14 (S21 plan, second review): a social post at an address of X is never
# published without a passed speaker check, whatever oEmbed answered, the person's accounts and
# the contributor's tier; a tweet held for review keeps no author in its address.
@pytest.mark.parametrize(
    "read",
    [
        tweet(),
        tweet(author="autre_compte"),
        tweet(author="ancien_compte"),
        tweet(is_retweet=True),
        tweet(day=None),
        tweet(day=date(2025, 3, 1)),
        TweetUnavailable("not_found"),
        TweetUnavailable("forbidden"),
        TweetUnavailable("no_embed"),
        FetchFailure(FetchOutcome.REFUSED, "too_large"),
    ],
)
@pytest.mark.parametrize("accounts", [CHECKED, XAccounts(wikidata=("compte_fictif",)), XAccounts()])
@pytest.mark.parametrize("words", [TWEET_WORDS, PageText(paragraphs=())], ids=["words", "none"])
def test_a_tweet_is_never_published_without_a_passed_speaker_check(
    read: TweetRead, accounts: XAccounts, words: PageText
) -> None:
    checks = check_tweet(read, accounts=accounts, reader=FakeReader(tweet=words))

    speaker = found(checks)[CheckKind.SPEAKER_IDENTITY]
    for tier in ContributorTier:
        if decided(checks, tier)[0] is ContributionStatus.PUBLISHED:
            assert speaker == (PASS, "checked_account")
    if speaker[0] is not PASS:
        assert checks.entry.source.url == f"https://x.com/i/web/status/{TWEET_ID}"
    for finding in checks.findings:
        assert "compte" not in str(finding.details)
        assert finding.code in PUBLIC_CODES  # a contributor reads why


# Principle 1 (review of part e): words a checked account puts between quotation marks are
# another speaker's, or may be; they are never published alone as the person's own.
def test_words_a_checked_account_quotes_in_its_tweet_wait_for_review() -> None:
    quoting = PageText(
        paragraphs=(Paragraph(f"Mon adversaire fictif a déclaré : « {PAGE_WORDS} » Inacceptable."),)
    )

    checks = check_tweet(tweet(), accounts=CHECKED, reader=FakeReader(tweet=quoting))

    assert found(checks)[CheckKind.TEXT_MATCH] == (REVIEW, "quoted_in_tweet")
    assert found(checks)[CheckKind.SPEAKER_IDENTITY] == (PASS, "checked_account")
    for tier in ContributorTier:
        assert decided(checks, tier)[0] is ContributionStatus.AWAITING_REVIEW
    assert checks.entry.text == QUOTE  # the words as they were typed, until a moderator looks
    assert checks.found_text == PAGE_WORDS  # the tweet's own characters, beside them


def test_a_busy_oembed_is_tried_again_later() -> None:
    result = verify_entry(
        tweet_entry(),
        FetchFailure(FetchOutcome.TRANSIENT, "http_429"),
        staged=None,
        reader=FakeReader(),
        publishers=PUBLISHERS,
        names=NAMES,
        accounts=CHECKED,
    )

    assert result == TryLater("http_429")


# An id from before 2010 tells no instant: the day oEmbed writes is the only one there is. An
# invented id and day (no public tweet has an id below 20): never a real tweet.
def test_an_old_tweet_keeps_the_day_oembed_writes() -> None:
    old = tweet(status_id="7", day=date(2006, 3, 9))
    proposed = entry(source={"url": "https://x.com/compte_fictif/status/7", "kind": "social_post"})

    checks = verify_entry(
        proposed,
        old,
        staged=STAGED,
        reader=FakeReader(),
        publishers=PUBLISHERS,
        names=NAMES,
        accounts=CHECKED,
    )

    assert isinstance(checks, EntryChecks)
    assert found(checks)[CheckKind.URL_REACHABLE] == (PASS, "reachable")
    assert checks.entry.spoken_at is not None
    assert checks.entry.spoken_at.day == date(2006, 3, 9)


def test_a_web_page_needs_its_page() -> None:
    assert needs_page(entry()) is True
    with pytest.raises(ValueError, match="page"):
        verify_entry(
            entry(), None, staged=None, reader=FakeReader(), publishers=PUBLISHERS, names=NAMES
        )
    with pytest.raises(ValueError, match="page"):
        verify_entry(
            entry(source={"url": "https://x.com/compte_fictif"}),
            fetched(),
            staged=None,
            reader=FakeReader(),
            publishers=PUBLISHERS,
            names=NAMES,
        )


_FIXED_CODE = re.compile(r"^[a-z0-9_./-]+$")


@pytest.mark.parametrize(
    "received",
    [
        fetched(),
        fetched("https://blog-fictif.example/billet"),
        FetchFailure(FetchOutcome.NOT_FOUND, "not_found"),
        FetchFailure(FetchOutcome.REFUSED, "forbidden"),
    ],
    ids=["found", "unknown", "gone", "refused"],
)
@pytest.mark.parametrize(
    "page", [ARTICLE, WITHOUT_THE_QUOTE, None], ids=["with", "without", "slow"]
)
def test_findings_hold_fixed_codes_only(received: Any, page: PageText | None) -> None:
    checks = check(entry(), received, reader=FakeReader(page))

    for finding in checks.findings:
        for value in finding.details.values():
            assert isinstance(value, str)
            assert _FIXED_CODE.fullmatch(value), value
            assert "fictif" not in value
            assert "classes" not in value


def test_a_finding_becomes_a_check_of_the_verifier() -> None:
    contribution_id = ContributionId(uuid7())
    finding = Finding(CheckKind.URL_REACHABLE, CheckResult.FAIL, "not_found")

    stored = finding.check(contribution_id, engine_version="0.1.0", created_at=NOW)

    assert (stored.contribution_id, stored.kind, stored.result) == (
        contribution_id,
        CheckKind.URL_REACHABLE,
        CheckResult.FAIL,
    )
    assert (stored.engine, stored.engine_version) == (VERIFIER_ENGINE, "0.1.0")
    assert dict(stored.details) == {"code": "not_found"}
    assert stored.created_at == NOW
