# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rules of a batch of entries an importer uploads (roadmap S37, ADR-0037).

Every person, page and word here is invented: the persons are fictional QIDs, the pages belong
to a fictional newspaper.
"""

import hashlib
from datetime import UTC, datetime
from typing import Any

import pytest

from paroles.domain.contribution import CheckOutcome
from paroles.domain.entry_format import (
    DEFAULT_MAX_TEXT_CHARS,
    EntryError,
    EntryErrorCode,
    EntryV1,
    Licence,
)
from paroles.domain.enums import CheckKind, CheckResult
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.import_batch import (
    BATCH_FORMAT,
    BatchHeader,
    BatchLine,
    BatchPayload,
    BatchSample,
    SampleVerdict,
    checked_line,
    repeated_lines,
    sample_lines,
    sample_verdict,
)

C = EntryErrorCode
NEWSPAPER = "journal-fictif.fr"
PAGE = "https://www.journal-fictif.fr/politique/entretien-fictif"


def entry(**changes: Any) -> EntryV1:
    """A valid entry of a fictional person, with ``changes`` to its fields (``source`` merged)."""
    source = {"url": PAGE, "kind": "press_article", "license": "cc-by-4.0"}
    source.update(changes.pop("source", {}))
    data: dict[str, Any] = {
        "format": "paroles.statement/1",
        "person": {"wikidata_qid": "Q100000001"},
        "text": "Nous ouvrirons les bibliothèques le dimanche dans chaque quartier.",
        "language": "fr",
        "source": source,
        "attribution": {"method": "manual"},
        "provenance": {
            "adapter": "tableur-fictif",
            "adapter_version": "1",
            "retrieved_at": "2026-12-20T10:00:00+00:00",
        },
        **changes,
    }
    return EntryV1.model_validate(data)


def publisher_of(url: str) -> str | None:
    return NEWSPAPER if url.startswith("https://www.journal-fictif.fr/") else None


def check(
    line_entry: EntryV1, *, licence: Licence = Licence.CC_BY_4_0
) -> EntryV1 | list[EntryError]:
    return checked_line(
        7, line_entry, licence=licence, publisher_of=publisher_of, max_quote_chars=3_000
    )


# --- The sample ----------------------------------------------------------------------------------


def test_the_sample_of_a_seed_is_pinned() -> None:
    # The lines whose SHA-256 of "seed:line" are the smallest: the same lines for the same seed
    # on any machine, in any version of Python (a pseudo-random generator promises neither).
    assert sample_lines("graine-fixe", range(1, 51), 5) == (10, 24, 40, 45, 47)
    expected = sorted(
        sorted(range(1, 51), key=lambda n: hashlib.sha256(f"graine-fixe:{n}".encode()).hexdigest())[
            :5
        ]
    )
    assert list(sample_lines("graine-fixe", range(1, 51), 5)) == expected
    # Another seed draws other lines; fewer lines than asked are all drawn, in order.
    assert sample_lines("autre-graine", range(1, 51), 5) != (10, 24, 40, 45, 47)
    assert sample_lines("graine-fixe", [9, 3, 7], 5) == (3, 7, 9)
    assert sample_lines("graine-fixe", [], 5) == ()


# --- What a batch keeps --------------------------------------------------------------------------


def test_a_batch_payload_reads_back_what_it_wrote_and_refuses_another_format() -> None:
    batch = BatchPayload(
        licence=Licence.ETALAB_2_0,
        lines=(BatchLine(2, entry(source={"license": "etalab-2.0"})), BatchLine(5, entry())),
        skipped=(3,),
    )
    written = batch.payload()

    assert written["format"] == BATCH_FORMAT
    assert BatchPayload.read(written) == batch
    for broken in (
        {**written, "format": "paroles.import_batch/2"},
        {key: value for key, value in written.items() if key != "licence"},
        {**written, "entries": [{"line": 2}]},
    ):
        with pytest.raises(InvariantViolationError):
            BatchPayload.read(broken)


# Review of S37a: a batch's entries were validated at its upload, under the server's setting of
# the longest text; read again, they pass whatever that setting (else a batch with a longer line,
# stored under a higher one, could never be read nor sampled again).
def test_a_batch_is_read_again_whatever_the_length_of_its_texts() -> None:
    long = " ".join(["mot"] * (DEFAULT_MAX_TEXT_CHARS // 4 + 1))
    stored = EntryV1.model_validate(
        entry(source={"license": "etalab-2.0"}).to_json_dict() | {"text": long},
        context={"max_text_chars": len(long)},
    )
    written = BatchPayload(Licence.ETALAB_2_0, (BatchLine(1, stored),)).payload()

    assert BatchPayload.read(written).lines[0].entry.text == long


# S37-a62: what its importer's pages read of a batch, without validating its entries again.
def test_the_header_of_a_batch_counts_its_entries_without_reading_them() -> None:
    written = BatchPayload(
        licence=Licence.ETALAB_2_0,
        lines=(BatchLine(2, entry(source={"license": "etalab-2.0"})), BatchLine(5, entry())),
        skipped=(3,),
    ).payload()

    assert BatchHeader.read(written) == BatchHeader(Licence.ETALAB_2_0, entries=2, skipped=(3,))
    for broken in (
        {**written, "format": "paroles.import_batch/2"},
        {key: value for key, value in written.items() if key != "licence"},
        {**written, "skipped": "3"},
    ):
        with pytest.raises(InvariantViolationError):
            BatchHeader.read(broken)


# --- The rules of a line -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "field", "code"),
    [
        ({"source": {"url": "https://192.168.1.10/entretien"}}, "source.url", C.NOT_PUBLIC),
        ({"source": {"url": "https://intranet.local/entretien"}}, "source.url", C.NOT_PUBLIC),
        (
            {"source": {"url": "https://lectrice:secret@www.journal-fictif.fr/a"}},
            "source.url",
            C.CREDENTIALS,
        ),
        (
            {"source": {"url": "https://x.com/compte_fictif/status/1234567890123456789"}},
            "source.url",
            C.X_ADDRESS,
        ),
        ({"source": {"url": "https://x.com/compte_fictif"}}, "source.url", C.X_ADDRESS),
        ({"source": {"url": "https://nitter.net/compte_fictif"}}, "source.url", C.X_ADDRESS),
        ({"source": {"kind": "social_post"}}, "source.kind", C.KIND_NOT_IN_BATCH),
        ({"source": {"kind": "audio"}}, "source.kind", C.KIND_NOT_IN_BATCH),
        ({"source": {"kind": "video"}}, "source.kind", C.KIND_NOT_IN_BATCH),
    ],
)
def test_a_line_the_contribution_rules_refuse_is_an_error_of_its_line(
    changes: dict[str, Any], field: str, code: EntryErrorCode
) -> None:
    errors = check(entry(**changes))

    assert isinstance(errors, list)
    assert EntryError(7, field, errors[0].message, code) in errors
    assert all(error.line == 7 for error in errors)


# Review of S37a: a reader sees the title and the publication day of a source, and nothing
# checks what a file says of them (the sample reads the words only): a line gives neither.
@pytest.mark.parametrize(
    ("source", "field"),
    [
        ({"title": "Entretien du matin, édition fictive"}, "source.title"),
        ({"published_at": "2026-03-02"}, "source.published_at"),
    ],
)
def test_a_line_that_titles_or_dates_its_source_is_an_error_of_its_line(
    source: dict[str, str], field: str
) -> None:
    errors = check(entry(source=source))

    assert isinstance(errors, list)
    assert [(error.field, error.code) for error in errors] == [(field, C.FIELD_NOT_IN_BATCH)]


# Review of S37a: a batch holds texts, so a line never gives the moment of a recording (a
# reader would see it as a time in the source); the characters of the words in the text are kept.
def test_a_line_that_gives_a_moment_of_a_recording_is_an_error_of_its_line() -> None:
    errors = check(entry(locator={"start_ms": 61_000, "end_ms": 64_500}))

    assert isinstance(errors, list)
    assert [(error.field, error.code) for error in errors] == [
        ("locator.start_ms", C.FIELD_NOT_IN_BATCH),
        ("locator.end_ms", C.FIELD_NOT_IN_BATCH),
    ]
    kept = check(entry(locator={"char_start": 0, "char_end": 12}))
    assert isinstance(kept, EntryV1)
    assert kept.locator is not None
    assert (kept.locator.char_start, kept.locator.char_end) == (0, 12)


# Review of S37a: a recording or a social post is never in a batch, whatever kind the line
# declares: the known hosts of videos, sounds and social networks are refused by their address.
@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=fictif00000",
        "https://youtu.be/fictif00000",
        "https://www.dailymotion.com/video/xfictif",
        "https://vimeo.com/123456789",
        "https://www.tiktok.com/@compte_fictif/video/1234567890",
        "https://soundcloud.com/compte-fictif/entretien",
        "https://podcasts.apple.com/fr/podcast/fictif/id123456789",
        "https://m.facebook.com/compte.fictif/posts/123456789",
        "https://www.instagram.com/p/Fictif000/",
        "https://bsky.app/profile/fictif.example/post/3fictif",
        # Review of the S37a fixes: the brands' other names and short links, and the sites of the
        # recordings of the assemblies and of public television.
        "https://fb.com/compte.fictif/videos/123456789",
        "https://fb.me/compte.fictif",
        "https://www.youtube.fr/watch?v=fictif00000",
        "https://instagr.am/p/Fictif000/",
        "https://redd.it/fictif",
        "https://lnkd.in/fictif",
        "https://music.apple.com/fr/album/fictif/123456789",
        "https://spoti.fi/fictif",
        "https://videos.assemblee-nationale.fr/video.123456.seance-fictive",
        "https://videos.senat.fr/video.123456.seance-fictive",
        "https://www.france.tv/france-2/emission-fictive/123456-entretien.html",
    ],
)
def test_an_address_of_a_recording_or_a_social_network_is_never_in_a_batch(url: str) -> None:
    errors = check(entry(source={"url": url, "kind": "press_article"}))

    assert isinstance(errors, list)
    assert [(error.field, error.code) for error in errors] == [("source.url", C.KIND_NOT_IN_BATCH)]


def test_a_site_whose_name_ends_like_a_video_host_is_read_as_any_page() -> None:
    assert isinstance(check(entry(source={"url": "https://notyoutube.com/entretien"})), EntryV1)


def test_a_long_text_is_refused_under_all_rights_reserved_and_kept_under_an_open_licence() -> None:
    closed = entry(text="mot " * 1_000, source={"license": "all-rights-reserved"})
    errors = check(closed, licence=Licence.ALL_RIGHTS_RESERVED)
    assert isinstance(errors, list)
    assert [(error.field, error.code) for error in errors] == [("text", C.TOO_LONG)]

    opened = entry(text="mot " * 1_000, source={"license": "etalab-2.0"})
    assert isinstance(check(opened, licence=Licence.ETALAB_2_0), EntryV1)


def test_a_line_under_another_licence_than_declared_is_an_error_of_its_line() -> None:
    errors = check(entry(source={"license": "cc0-1.0"}), licence=Licence.CC_BY_4_0)

    assert isinstance(errors, list)
    assert [(error.field, error.code) for error in errors] == [
        ("source.license", C.LICENCE_DIFFERS)
    ]


def test_a_publisher_not_the_one_of_its_address_is_an_error_of_its_line() -> None:
    # The trust of a publisher comes from the registry, by the address: a file never names an
    # official one for a page of another site.
    claimed = entry(source={"publisher_domain": "assemblee-nationale.fr"})
    errors = check(claimed)
    assert isinstance(errors, list)
    assert [(error.field, error.code) for error in errors] == [
        ("source.publisher_domain", C.PUBLISHER_DIFFERS)
    ]
    elsewhere = check(
        entry(source={"url": "https://autre-site.fr/a", "publisher_domain": NEWSPAPER})
    )
    assert isinstance(elsewhere, list)
    assert [error.code for error in elsewhere] == [C.PUBLISHER_DIFFERS]

    assert isinstance(check(entry(source={"publisher_domain": NEWSPAPER})), EntryV1)
    assert isinstance(check(entry()), EntryV1)


def test_a_line_keeps_its_page_as_a_reader_types_it() -> None:
    kept = check(entry(source={"url": PAGE + "?utm_source=lettre&page=2#haut"}))

    assert isinstance(kept, EntryV1)
    assert kept.source.url == PAGE + "?page=2"
    assert kept.text == entry().text


# Review of S37a: http and https serve one page to the fetcher; the same words on both are the
# same line twice (else a twin of a contradicted sampled line would go public unread).
def test_the_same_words_on_one_page_over_http_and_https_are_repeated() -> None:
    first = BatchLine(1, entry())
    again = BatchLine(2, entry(source={"url": PAGE.replace("https://", "http://", 1)}))

    assert [(error.line, error.code) for error in repeated_lines([first, again])] == [
        (2, C.REPEATED_IN_FILE)
    ]


def test_the_same_words_twice_on_one_source_are_an_error_of_the_second_line() -> None:
    first = entry()
    again = entry(text="Nous ouvrirons les bibliothèques, le dimanche, dans chaque quartier !")
    other_page = entry(source={"url": PAGE + "-suite"})
    other_person = entry(person={"wikidata_qid": "Q100000002"})

    errors = repeated_lines(
        [
            BatchLine(1, first),
            BatchLine(4, other_page),
            BatchLine(6, other_person),
            BatchLine(9, again),
        ]
    )

    assert [(error.line, error.field, error.code) for error in errors] == [
        (9, "text", C.REPEATED_IN_FILE)
    ]


# --- What the sample found on a line -------------------------------------------------------------

K = CheckKind
R = CheckResult


def outcomes(*pairs: tuple[CheckKind, CheckResult]) -> tuple[CheckOutcome, ...]:
    return tuple(CheckOutcome(kind, result) for kind, result in pairs)


@pytest.mark.parametrize(
    ("found", "verdict"),
    [
        (
            outcomes(
                (K.SCHEMA_VALID, R.PASS),
                (K.URL_REACHABLE, R.PASS),
                (K.TEXT_MATCH, R.PASS),
                (K.PUBLISHER_ALLOWLIST, R.FAIL),
                (K.ARCHIVE_CREATED, R.ERROR),
            ),
            SampleVerdict.FOUND,
        ),
        (
            outcomes((K.URL_REACHABLE, R.PASS), (K.TEXT_MATCH, R.FAIL)),
            SampleVerdict.CONTRADICTED,
        ),
        (
            outcomes((K.TEXT_MATCH, R.PASS), (K.SPEAKER_IDENTITY, R.FAIL)),
            SampleVerdict.CONTRADICTED,
        ),
        (
            outcomes((K.URL_REACHABLE, R.PASS), (K.TEXT_MATCH, R.NEEDS_REVIEW)),
            SampleVerdict.HELD,
        ),
        (
            outcomes((K.TEXT_MATCH, R.PASS), (K.SPEAKER_IDENTITY, R.NEEDS_REVIEW)),
            SampleVerdict.HELD,
        ),
        (
            outcomes((K.URL_REACHABLE, R.FAIL), (K.TEXT_MATCH, R.NEEDS_REVIEW)),
            SampleVerdict.UNREAD,
        ),
        (outcomes((K.URL_REACHABLE, R.ERROR)), SampleVerdict.UNREAD),
        (outcomes((K.URL_REACHABLE, R.PASS), (K.TEXT_MATCH, R.ERROR)), SampleVerdict.UNREAD),
        (outcomes(), SampleVerdict.UNREAD),
    ],
)
def test_a_sampled_line_is_found_contradicted_held_or_unread_by_its_findings(
    found: tuple[CheckOutcome, ...], verdict: SampleVerdict
) -> None:
    assert sample_verdict(found) is verdict


def test_a_sample_names_its_lines_once_each_in_order_with_its_seed() -> None:
    drawn = datetime(2026, 12, 22, tzinfo=UTC)
    batch = ContributionId(uuid7())

    assert BatchSample(batch, "graine", (1, 4, 9), drawn).lines == (1, 4, 9)
    for seed, lines, at in (
        ("", (1,), drawn),
        ("graine", (4, 1), drawn),
        ("graine", (1, 1), drawn),
        ("graine", (0, 2), drawn),
        ("graine", (1,), drawn.replace(tzinfo=None)),
    ):
        with pytest.raises(InvariantViolationError):
            BatchSample(batch, seed, lines, at)
