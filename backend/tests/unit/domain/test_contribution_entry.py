# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a contributor proposes, and the entry ``paroles.statement/1`` it becomes (roadmap S20,
ADR-0033). Fictional persons and invented words only."""

import re
from datetime import UTC, date, datetime
from typing import Any

import pytest

from paroles.domain.contribution_entry import (
    CONTRIBUTION_ADAPTER,
    StatementProposal,
    proposal_entry,
)
from paroles.domain.entry_format import FORMAT_V1, EntryV1, Licence, PartialDate
from paroles.domain.enums import AttributionMethod, DatePrecision, SourceKind
from paroles.domain.errors import ProposalRefusal, ProposalRefusedError
from paroles.domain.recordings import MediaSpan

QID = "Q123456789"
SUBMITTED = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
TEXT = "Ces mots sont inventés pour le test : il faut rouvrir la ligne de train du village."


def proposal(**changes: Any) -> StatementProposal:
    fields: dict[str, Any] = {
        "text": TEXT,
        "language": "fr",
        "source_url": "https://www.journal-exemple.fr/politique/article-42",
        "source_kind": SourceKind.PRESS_ARTICLE,
        "spoken_at": PartialDate(date(2026, 11, 1), DatePrecision.MONTH),
        "timestamp": None,
    }
    return StatementProposal(**(fields | changes))


def entry_of(proposed: StatementProposal, *, max_quote_chars: int = 3_000) -> EntryV1:
    return proposal_entry(
        proposed, wikidata_qid=QID, submitted_at=SUBMITTED, max_quote_chars=max_quote_chars
    )


# S20-T6: a contribution is stored as an entry of the one format every statement enters by; the
# pipeline then writes it as it writes an import (docs/11-format-entree.md).
def test_a_proposal_becomes_an_entry_of_the_format() -> None:
    entry = entry_of(proposal())

    assert entry.format == FORMAT_V1
    assert entry.person.wikidata_qid == QID
    assert entry.text == TEXT
    assert entry.language == "fr"
    assert entry.spoken_at == PartialDate(date(2026, 11, 1), DatePrecision.MONTH)
    assert entry.source.url == "https://www.journal-exemple.fr/politique/article-42"
    assert entry.source.kind is SourceKind.PRESS_ARTICLE
    # A short quotation: the source keeps its rights. The trust of a publisher comes from the
    # registry when the contribution is decided, never from the contributor.
    assert entry.source.license is Licence.ALL_RIGHTS_RESERVED
    assert entry.source.publisher_domain is None
    assert entry.source.title is None
    assert entry.locator is None
    assert entry.attribution.method is AttributionMethod.MANUAL
    assert entry.provenance.adapter == CONTRIBUTION_ADAPTER
    assert entry.provenance.adapter_version == "1"
    assert entry.provenance.retrieved_at == SUBMITTED
    assert entry.provenance.source_record_id is None
    # What is stored reads back as the same entry.
    assert EntryV1.model_validate(entry.to_json_dict()) == entry


def test_a_moment_of_a_video_becomes_the_locator_of_its_entry() -> None:
    entry = entry_of(
        proposal(
            source_url="https://video.exemple.fr/emission/12",
            source_kind=SourceKind.VIDEO,
            timestamp=MediaSpan(start_ms=61_000, end_ms=75_500),
        )
    )

    assert entry.locator is not None
    assert (entry.locator.start_ms, entry.locator.end_ms) == (61_000, 75_500)
    assert (entry.locator.char_start, entry.locator.char_end) == (None, None)


def test_the_date_of_the_words_is_optional() -> None:
    assert entry_of(proposal(spoken_at=None)).spoken_at is None


# S20-T7: the source is the page of a public site, which S21 will read and every reader may open:
# no address of a machine, no reserved or local name, no port, no user name or password in it.
# (ftp, data, javascript, no host and spaces were already refused by the entry format.)
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/compte-rendu",
        "http://127.1/",
        "http://0x7f.0.0.1/",
        "http://2130706433/",
        "http://[::1]/",
        "http://[2001:db8::1]/page",
        "http://[::1/",
        "http://localhost/",
        "http://intranet/",
        "https://imprimante.local/",
        "https://box.home.arpa/",
        "https://service.localhost/",
        "https://serveur.internal/",
        "https://wiki.intranet/",
        "https://nas.private/",
        "https://site.test/",
        "https://site.example/",
        "https://site.invalid/",
        "https://site.onion/",
        "https://journal-exemple.fr./article",
        "https://bücher.de/livre",
        "https://camille:secret@journal-exemple.fr/article",
        "https://camille@journal-exemple.fr/article",
        "https://journal-exemple.fr:8443/article",
        "https://journal-exemple.fr:443/article",
        "https://journal_exemple.fr/article",
        "ftp://journal-exemple.fr/article",
        "data:text/plain,des-mots",
        "javascript:alert(1)",
        "https:///article",
        "https://journal-exemple.fr/un article",
    ],
)
def test_a_source_that_is_not_the_page_of_a_public_site_is_refused(url: str) -> None:
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(source_url=url))

    assert refused.value.field == ("source", "url")
    assert url not in str(refused.value)


# S20-T7: the address is kept as a reader would type it, without what follows the page (a
# fragment) nor what tracks who shared it (utm_*, fbclid, gclid, si...).
@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        (
            "HTTPS://WWW.Journal-Exemple.FR/Politique/Article?id=3#commentaires",
            "https://www.journal-exemple.fr/Politique/Article?id=3",
        ),
        (
            "https://journal-exemple.fr/a?utm_source=x&id=3&fbclid=abc&UTM_Medium=y",
            "https://journal-exemple.fr/a?id=3",
        ),
        ("https://journal-exemple.fr/a?gclid=1&msclkid=2", "https://journal-exemple.fr/a"),
        ("https://journal-exemple.fr", "https://journal-exemple.fr/"),
        ("https://xn--bcher-kva.de/livre?q=a%20b&r=", "https://xn--bcher-kva.de/livre?q=a%20b&r="),
    ],
)
def test_the_source_is_kept_as_the_address_of_its_page(sent: str, kept: str) -> None:
    assert entry_of(proposal(source_url=sent)).source.url == kept


def test_a_recording_is_kept_without_what_tracks_who_shared_it() -> None:
    sent = proposal(
        source_url="https://www.youtube.com/watch?v=abc123&si=partage",
        source_kind=SourceKind.VIDEO,
        timestamp=MediaSpan(start_ms=65_000, end_ms=90_000),
    )

    assert entry_of(sent).source.url == "https://www.youtube.com/watch?v=abc123"


# S20-T8: words in an audio or a video are found by their moment in it (CLAUDE.md principle 1: a
# timestamp for audio and video), within a day; a text has no moment to give.
DAY_MS = 24 * 60 * 60 * 1_000
MEDIA = (SourceKind.AUDIO, SourceKind.VIDEO)
TEXTS = tuple(kind for kind in SourceKind if kind not in MEDIA)
MEDIA_CASES = [
    pytest.param(kind, span, field, id=f"{kind.value}-{name}")
    for kind in MEDIA
    for name, span, field in (
        ("no-moment", None, ("timestamp",)),
        ("a-whole-day", MediaSpan(start_ms=0, end_ms=DAY_MS), None),
        ("longer-than-a-day", MediaSpan(start_ms=0, end_ms=DAY_MS + 1), ("timestamp", "end_ms")),
        (
            "starts-before-the-start",
            MediaSpan(start_ms=-1, end_ms=5_000),
            ("timestamp", "start_ms"),
        ),
        ("ends-as-it-starts", MediaSpan(start_ms=5_000, end_ms=5_000), ("timestamp",)),
        ("ends-before-it-starts", MediaSpan(start_ms=6_000, end_ms=5_000), ("timestamp",)),
    )
] + [
    pytest.param(kind, span, field, id=f"{kind.value}-{name}")
    for kind in TEXTS
    for name, span, field in (
        ("no-moment", None, None),
        ("a-moment", MediaSpan(start_ms=0, end_ms=5_000), ("timestamp",)),
    )
]


@pytest.mark.parametrize(("kind", "span", "field"), MEDIA_CASES)
def test_media_needs_a_timestamp_within_a_day_and_text_takes_none(
    kind: SourceKind, span: MediaSpan | None, field: tuple[str, ...] | None
) -> None:
    proposed = proposal(source_kind=kind, timestamp=span)

    if field is None:
        entry = entry_of(proposed)
        assert entry.source.kind is kind
        assert (entry.locator is None) == (span is None)
        return
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposed)
    assert refused.value.field == field


# S20-T9: a contribution quotes words; a short quotation keeps the rights of its source
# (PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS, counted once trimmed).
def test_a_quote_is_at_most_the_configured_length() -> None:
    assert entry_of(proposal(text=f"  {TEXT}\n"), max_quote_chars=len(TEXT)).text == TEXT

    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(text=TEXT), max_quote_chars=len(TEXT) - 1)

    assert refused.value.field == ("text",)
    assert TEXT not in str(refused.value)
    assert "longer than" in str(refused.value)


# What the format refuses is refused on the field the contributor sent, without its value.
@pytest.mark.parametrize(
    ("changes", "field", "sent"),
    [
        ({"text": ""}, ("text",), None),
        ({"text": "   \n"}, ("text",), None),
        ({"text": "Des mots\x00 cachés"}, ("text",), "Des mots"),
        ({"language": "francais-du-sud-ouest"}, ("language",), "francais"),
        ({"language": "FR"}, ("language",), None),
        (
            {"source_url": "https://www.journal-exemple.fr/" + "secret-" * 300},
            ("source", "url"),
            "secret-",
        ),
    ],
    ids=["empty", "blank", "control-character", "not-a-language-tag", "upper-case", "too-long-url"],
)
def test_a_proposal_the_format_refuses_is_refused_on_its_field(
    changes: dict[str, Any], field: tuple[str, ...], sent: str | None
) -> None:
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(**changes))

    assert refused.value.field == field
    assert str(refused.value)
    if sent is not None:
        assert sent not in str(refused.value)


# S21-E2 (ADR-0030, ADR-0034 points 13 and 14): X is never read as a page. An address of X must be
# a tweet's, proposed as a social post without a date (the day comes from the tweet); a copy of X
# on another site is refused with the address to give instead. Nothing sent is echoed.
TWEET_ID = "1890000000000000001"
A_TWEET = f"https://x.com/compte_fictif/status/{TWEET_ID}"


@pytest.mark.parametrize(
    ("changes", "field", "rule"),
    [
        (
            {"source_url": A_TWEET, "source_kind": SourceKind.PRESS_ARTICLE},
            ("source", "kind"),
            "a tweet is a social post",
        ),
        ({"source_url": A_TWEET}, ("spoken_at",), "the day of a tweet comes from the tweet"),
        ({"source_url": "https://x.com/compte_fictif"}, ("source", "url"), "address of a tweet"),
        ({"source_url": "https://t.co/AbCdEf1234"}, ("source", "url"), "address of a tweet"),
        (
            {"source_url": "https://twitter.com/search?q=compte_fictif"},
            ("source", "url"),
            "address of a tweet",
        ),
        (
            {"source_url": f"https://nitter.net/compte_fictif/status/{TWEET_ID}"},
            ("source", "url"),
            "give its address on x.com",
        ),
        (
            {
                "source_url": "https://web.archive.org/web/20261217000000/"
                f"https://twitter.com/compte_fictif/status/{TWEET_ID}"
            },
            ("source", "url"),
            "give its address on x.com",
        ),
        (
            {
                "source_url": "https://web.archive.org/web/20261217000000/"
                f"https%3A%2F%2Fx.com%2Fcompte_fictif%2Fstatus%2F{TWEET_ID}"
            },
            ("source", "url"),
            "give its address on x.com",
        ),
        (
            {
                "source_url": "https://web.archive.org/web/20261217000000/"
                f"https://xcancel.com/compte_fictif/status/{TWEET_ID}"
            },
            ("source", "url"),
            "give its address on x.com",
        ),
    ],
    ids=[
        "not-a-social-post",
        "a-date",
        "a-profile",
        "a-short-link",
        "a-search",
        "nitter",
        "wayback",
        "wayback-percent-encoded",
        "wayback-of-a-front-end",
    ],
)
def test_an_x_address_must_be_a_tweet_posted_as_a_social_post_without_a_date(
    changes: dict[str, Any], field: tuple[str, ...], rule: str
) -> None:
    sent = {"source_kind": SourceKind.SOCIAL_POST} | changes
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(**sent))

    assert refused.value.field == field
    assert rule in str(refused.value)
    assert "compte_fictif" not in str(refused.value)
    assert TWEET_ID not in str(refused.value)


RECORDINGS = [
    "https://www.youtube.com/watch?v=VideoFictiv1",
    "https://youtu.be/VideoFictiv1",
    "https://m.youtube.com/watch?v=VideoFictiv1",
    "https://videos.assemblee-nationale.fr/video.99999999_fictive",
    "https://soundcloud.com/emission-fictive/episode-12",
    "https://podcasts.apple.com/fr/podcast/emission-fictive/id100000001",
]


# S22 (ADR-0031): the server never reads a recording, so words heard in one are proposed with
# their moment, for a moderator to listen to; as a text, its page would be read for words it
# does not hold.
@pytest.mark.parametrize("url", RECORDINGS)
@pytest.mark.parametrize(
    "kind",
    [
        SourceKind.PRESS_ARTICLE,
        SourceKind.SPEECH_TEXT,
        SourceKind.PARLIAMENT_RECORD,
        SourceKind.SOCIAL_POST,
    ],
)
def test_a_recording_address_is_proposed_only_as_an_audio_or_a_video(
    url: str, kind: SourceKind
) -> None:
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(source_url=url, source_kind=kind))

    assert refused.value.field == ("source", "kind")
    assert refused.value.reason is ProposalRefusal.RECORDING_KIND
    assert "an audio or a video" in str(refused.value)
    assert "Fictiv" not in str(refused.value)


# A guard of the rule above: the same addresses, as a video with its moment, are proposed.
@pytest.mark.parametrize("url", RECORDINGS)
def test_a_recording_address_as_a_video_with_its_moment_is_an_entry(url: str) -> None:
    entry = entry_of(
        proposal(
            source_url=url,
            source_kind=SourceKind.VIDEO,
            timestamp=MediaSpan(start_ms=65_000, end_ms=90_000),
        )
    )

    assert entry.source.kind is SourceKind.VIDEO


@pytest.mark.parametrize(
    "sent",
    [
        A_TWEET,
        f"https://twitter.com/compte_fictif/status/{TWEET_ID}?s=20&t=Partage1234",
        f"https://mobile.x.com/compte_fictif/status/{TWEET_ID}/photo/1#m",
    ],
)
def test_a_tweet_is_proposed_by_its_address_alone(sent: str) -> None:
    entry = entry_of(proposal(source_url=sent, source_kind=SourceKind.SOCIAL_POST, spoken_at=None))

    # What X adds to a link it shares (who shared it, how) is left out.
    assert entry.source.url == re.split(r"[?#]", sent, maxsplit=1)[0]
    assert entry.source.kind is SourceKind.SOCIAL_POST
    assert entry.spoken_at is None


# S24-A1: every refusal names its reason in a fixed word, which the site shows in plain French
# next to the field (frontend/src/i18n/fr.ts); never the value sent.
_R = ProposalRefusal
NITTER = f"https://nitter.net/compte_fictif/status/{TWEET_ID}"
REFUSALS = [
    pytest.param(
        {"source_url": "ftp://journal-exemple.fr/article"}, _R.NOT_A_PAGE, id="not-a-page"
    ),
    pytest.param({"source_url": "http://127.0.0.1/page"}, _R.NOT_PUBLIC, id="not-public"),
    pytest.param(
        {"source_url": "https://camille@journal-exemple.fr/article"},
        _R.CREDENTIALS,
        id="credentials",
    ),
    pytest.param(
        {"source_url": "https://x.com/compte_fictif", "spoken_at": None},
        _R.NOT_A_TWEET,
        id="not-a-tweet",
    ),
    pytest.param({"source_url": NITTER}, _R.COPY_OF_X, id="copy-of-x"),
    pytest.param({"source_url": A_TWEET, "spoken_at": None}, _R.TWEET_KIND, id="tweet-kind"),
    pytest.param(
        {"source_url": A_TWEET, "source_kind": SourceKind.SOCIAL_POST},
        _R.TWEET_DATE,
        id="tweet-date",
    ),
    pytest.param({"source_url": RECORDINGS[0]}, _R.RECORDING_KIND, id="recording-kind"),
    pytest.param(
        {"timestamp": MediaSpan(start_ms=0, end_ms=5_000)},
        _R.MOMENT_NOT_ALLOWED,
        id="moment-not-allowed",
    ),
    pytest.param({"source_kind": SourceKind.VIDEO}, _R.MOMENT_MISSING, id="moment-missing"),
    pytest.param(
        {"source_kind": SourceKind.VIDEO, "timestamp": MediaSpan(start_ms=-1, end_ms=5_000)},
        _R.MOMENT_NEGATIVE,
        id="moment-negative",
    ),
    pytest.param(
        {"source_kind": SourceKind.AUDIO, "timestamp": MediaSpan(start_ms=0, end_ms=DAY_MS + 1)},
        _R.MOMENT_BEYOND_A_DAY,
        id="moment-beyond-a-day",
    ),
    pytest.param(
        {"source_kind": SourceKind.VIDEO, "timestamp": MediaSpan(start_ms=5_000, end_ms=5_000)},
        _R.MOMENT_REVERSED,
        id="moment-reversed",
    ),
    pytest.param({"text": ""}, _R.EMPTY, id="empty"),
    pytest.param({"text": "   \n"}, _R.EMPTY, id="blank"),
    pytest.param({"text": "Des mots" + chr(0) + " cachés"}, _R.HIDDEN_CHARACTER, id="hidden"),
    pytest.param({"language": "FR"}, _R.MALFORMED, id="not-a-language-tag"),
    pytest.param(
        {"source_url": "https://www.journal-exemple.fr/" + "secret-" * 300},
        _R.TOO_LONG,
        id="too-long-url",
    ),
]


@pytest.mark.parametrize(("changes", "reason"), REFUSALS)
def test_every_refusal_names_its_reason(changes: dict[str, Any], reason: ProposalRefusal) -> None:
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(**changes))

    assert refused.value.reason is reason


def test_a_quote_longer_than_the_setting_is_refused_as_too_long() -> None:
    with pytest.raises(ProposalRefusedError) as refused:
        entry_of(proposal(text=TEXT), max_quote_chars=len(TEXT) - 1)

    assert refused.value.reason is ProposalRefusal.TOO_LONG
