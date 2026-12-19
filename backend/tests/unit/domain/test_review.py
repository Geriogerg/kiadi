# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a moderator's approval of a held contribution publishes (roadmap S25, ADR-0036; Q5 of
the plan). Pure, no I/O.

The page's own characters whenever the words were found on the kept copy; the contributor's
words only for an audio or a video, or when the copy could not show them, read at the source by
the moderator, who attests too that they are the person's; words outside quotation marks or
from an account that is not a checked one need the moderator to attest they are the person's.
Contradicted or differing words, words that are not the person's, a failed refusal check, a
dead link, no copy, an overlap with a statement that moderation hid or removed: never approved.
A reading that timed out is tried again.

Synthetic words of fictional persons.
"""

import pytest

from paroles.domain.duplicates import Overlap
from paroles.domain.enums import Attestation, CheckKind, CheckResult
from paroles.domain.review import (
    Approvable,
    ApprovalRefusal,
    CheckFound,
    NotApprovable,
    approval_basis,
)

TYPED = "nous ouvrirons douze classes l'an prochain"
PAGE = "Nous ouvrirons douze classes l’an prochain."
BOTH = frozenset({Attestation.READ_AT_SOURCE, Attestation.PERSONS_WORDS})
PASS, FAIL, REVIEW, ERROR = (
    CheckResult.PASS,
    CheckResult.FAIL,
    CheckResult.NEEDS_REVIEW,
    CheckResult.ERROR,
)


def basis(
    findings: tuple[CheckFound, ...],
    *,
    found_text: str | None = None,
    media: bool = False,
    has_copy: bool = True,
    copy_gone: bool = False,
) -> Approvable | NotApprovable:
    return approval_basis(
        findings,
        found_text=found_text,
        typed_text=TYPED,
        media=media,
        has_copy=has_copy,
        copy_gone=copy_gone,
    )


def replaced(findings: tuple[CheckFound, ...], *changes: CheckFound) -> tuple[CheckFound, ...]:
    """``findings`` with each of ``changes`` in place of the finding of its kind, or added."""
    kinds = {change.kind for change in changes}
    return (*(f for f in findings if f.kind not in kinds), *changes)


def read(result: CheckResult, code: str) -> tuple[CheckFound, ...]:
    """The findings of a page read from its kept copy, the words' check being ``code``."""
    return (
        CheckFound(CheckKind.SCHEMA_VALID, PASS, "valid"),
        CheckFound(CheckKind.URL_REACHABLE, PASS, "reachable"),
        CheckFound(CheckKind.TEXT_MATCH, result, code),
        CheckFound(CheckKind.PUBLISHER_ALLOWLIST, FAIL, "unknown_publisher"),
        CheckFound(CheckKind.ARCHIVE_CREATED, PASS, "staged"),
        CheckFound(CheckKind.PUBLIC_FIGURE, PASS, "active_person"),
        CheckFound(CheckKind.DUPLICATE, PASS, "no_duplicate"),
    )


# S25-a9
@pytest.mark.parametrize(
    ("result", "code"),
    [
        (PASS, "verbatim"),  # held for another reason: its publisher, its day, an overlap
        (REVIEW, "too_short"),
        (REVIEW, "partial_sentence"),
        (REVIEW, "final_mark"),
        (REVIEW, "elided"),  # the page's own words hold the ellipsis
    ],
)
def test_the_pages_words_are_approved_when_they_were_found_on_the_copy(
    result: CheckResult, code: str
) -> None:
    basis = approval_basis(
        read(result, code), found_text=PAGE, typed_text=TYPED, media=False, has_copy=True
    )

    assert basis == Approvable(text=PAGE, from_page=True, needs=frozenset())
    assert Attestation.READ_AT_SOURCE not in basis.needs


# S25-a10
@pytest.mark.parametrize(
    ("result", "code"),
    [
        (ERROR, "paywalled"),
        (ERROR, "unreadable"),
        (ERROR, "no_text"),
        (REVIEW, "no_text"),  # a tweet that shows no words (a picture): its check is held
        (REVIEW, "not_found_partial_page"),
        (REVIEW, "outside_article"),
    ],
)
def test_the_contributors_words_need_reading_at_the_source_only_when_the_copy_is_silent(
    result: CheckResult, code: str
) -> None:
    # Read at the source by the moderator, never by the checks: whether they are the person's
    # (between quotation marks, not the journalist's) is the moderator's to attest too.
    assert basis(read(result, code)) == Approvable(text=TYPED, from_page=False, needs=BOTH)
    # Words the copy shows are the page's, whatever the code says.
    assert basis(read(PASS, "verbatim"), found_text=PAGE) == Approvable(
        text=PAGE, from_page=True, needs=frozenset()
    )


def test_an_audio_or_a_video_publishes_the_words_its_moderator_heard_at_the_moment_given() -> None:
    heard = (
        CheckFound(CheckKind.SCHEMA_VALID, PASS, "valid"),
        CheckFound(CheckKind.ASR_MATCH, REVIEW, "transcription_not_connected"),
        CheckFound(CheckKind.PUBLIC_FIGURE, PASS, "active_person"),
        CheckFound(CheckKind.DUPLICATE, PASS, "no_duplicate"),
    )

    # Whose voice it is at that moment is the moderator's to attest too.
    assert basis(heard, media=True, has_copy=False) == Approvable(
        text=TYPED, from_page=False, needs=BOTH
    )


# S25-a11
@pytest.mark.parametrize(
    ("text_check", "speaker"),
    [
        ((REVIEW, "outside_quotation_marks"), None),
        ((REVIEW, "quoted_in_tweet"), (PASS, "checked_account")),
        ((PASS, "verbatim"), (REVIEW, "wikidata_account")),
        ((PASS, "verbatim"), (REVIEW, "other_account")),
    ],
)
def test_words_outside_quotation_marks_or_of_an_unchecked_account_need_the_persons_word(
    text_check: tuple[CheckResult, str], speaker: tuple[CheckResult, str] | None
) -> None:
    findings = read(*text_check)
    if speaker is not None:
        findings = replaced(findings, CheckFound(CheckKind.SPEAKER_IDENTITY, *speaker))

    assert basis(findings, found_text=PAGE) == Approvable(
        text=PAGE, from_page=True, needs=frozenset({Attestation.PERSONS_WORDS})
    )


# Review of S25a: a cut quote held first for its ellipsis is read with its other reasons.
def test_a_cut_quote_outside_quotation_marks_needs_the_persons_word() -> None:
    findings = replaced(
        read(REVIEW, "elided"),
        CheckFound(CheckKind.TEXT_MATCH, REVIEW, "elided", also=("outside_quotation_marks",)),
    )

    assert basis(findings, found_text=PAGE) == Approvable(
        text=PAGE, from_page=True, needs=frozenset({Attestation.PERSONS_WORDS})
    )


def test_a_cut_quote_across_two_quotations_is_not_the_persons_words() -> None:
    findings = replaced(
        read(REVIEW, "elided"),
        CheckFound(CheckKind.TEXT_MATCH, REVIEW, "elided", also=("across_quotations",)),
    )

    assert basis(findings, found_text=PAGE) == NotApprovable(ApprovalRefusal.NOT_THE_PERSONS_WORDS)


def test_a_tweet_that_shows_no_words_from_an_unchecked_account_needs_both_attestations() -> None:
    findings = replaced(
        read(REVIEW, "no_text"), CheckFound(CheckKind.SPEAKER_IDENTITY, REVIEW, "other_account")
    )

    assert basis(findings) == Approvable(text=TYPED, from_page=False, needs=BOTH)


# S25-a12
@pytest.mark.parametrize(
    ("findings", "found_text", "refusal"),
    [
        (read(FAIL, "not_found"), None, ApprovalRefusal.CONTRADICTED),
        (read(REVIEW, "near_match"), None, ApprovalRefusal.WORDS_DIFFER),
        (read(REVIEW, "accents"), None, ApprovalRefusal.WORDS_DIFFER),
        (read(REVIEW, "incise_removed"), None, ApprovalRefusal.WORDS_DIFFER),
        (
            read(REVIEW, "elided"),
            None,
            ApprovalRefusal.WORDS_DIFFER,
        ),  # the typed words left some out
        (read(REVIEW, "a_code_of_a_later_check"), None, ApprovalRefusal.WORDS_DIFFER),
        # Found, but with words that are not the person's: a journalist's, an interviewer's.
        (read(REVIEW, "incise"), PAGE, ApprovalRefusal.NOT_THE_PERSONS_WORDS),
        (read(REVIEW, "across_quotations"), PAGE, ApprovalRefusal.NOT_THE_PERSONS_WORDS),
        (read(REVIEW, "question_turn"), PAGE, ApprovalRefusal.NOT_THE_PERSONS_WORDS),
        (
            replaced(
                read(PASS, "verbatim"), CheckFound(CheckKind.SPEAKER_IDENTITY, REVIEW, "retweet")
            ),
            PAGE,
            ApprovalRefusal.NOT_THE_PERSONS_WORDS,
        ),
        # A check that refuses: the person is no longer active, the words are now public there.
        (
            replaced(
                read(PASS, "verbatim"),
                CheckFound(CheckKind.PUBLIC_FIGURE, FAIL, "person_not_active"),
            ),
            PAGE,
            ApprovalRefusal.REFUSED_CHECK,
        ),
        (
            replaced(
                read(PASS, "verbatim"), CheckFound(CheckKind.DUPLICATE, FAIL, "already_present")
            ),
            PAGE,
            ApprovalRefusal.REFUSED_CHECK,
        ),
        (
            replaced(
                read(PASS, "verbatim"),
                CheckFound(CheckKind.SCHEMA_VALID, FAIL, "x_address_not_a_tweet"),
            ),
            PAGE,
            ApprovalRefusal.REFUSED_CHECK,
        ),
    ],
)
def test_contradicted_differing_or_retweeted_words_are_never_approved(
    findings: tuple[CheckFound, ...], found_text: str | None, refusal: ApprovalRefusal
) -> None:
    assert basis(findings, found_text=found_text) == NotApprovable(refusal)


# S25-a13: a reading of the copy that took too long (or failed in a way no check names) says
# nothing of the page: never the contributor's words on the moderator's word, try again.
@pytest.mark.parametrize("code", ["extraction_timeout", "an_error_of_a_later_reader"])
def test_a_reading_that_timed_out_is_tried_again_never_attested(code: str) -> None:
    assert basis(read(ERROR, code)) == NotApprovable(ApprovalRefusal.TRY_AGAIN)


# S25-a14
def test_without_a_copy_only_an_audio_or_a_video_is_approved() -> None:
    not_kept = replaced(
        read(ERROR, "paywalled"), CheckFound(CheckKind.ARCHIVE_CREATED, ERROR, "not_staged")
    )
    refused = (
        CheckFound(CheckKind.SCHEMA_VALID, PASS, "valid"),
        CheckFound(CheckKind.URL_REACHABLE, ERROR, "robots_disallow"),
        CheckFound(CheckKind.PUBLIC_FIGURE, PASS, "active_person"),
        CheckFound(CheckKind.DUPLICATE, PASS, "no_duplicate"),
    )
    gone = (
        CheckFound(CheckKind.SCHEMA_VALID, PASS, "valid"),
        CheckFound(CheckKind.URL_REACHABLE, FAIL, "http_status"),
        CheckFound(CheckKind.TEXT_MATCH, REVIEW, "page_not_found"),
        CheckFound(CheckKind.PUBLIC_FIGURE, PASS, "active_person"),
        CheckFound(CheckKind.DUPLICATE, PASS, "no_duplicate"),
    )

    assert basis(not_kept, has_copy=False) == NotApprovable(ApprovalRefusal.NO_COPY)
    assert basis(refused, has_copy=False) == NotApprovable(ApprovalRefusal.NO_COPY)
    assert basis(gone, has_copy=False) == NotApprovable(ApprovalRefusal.UNREACHABLE)
    assert basis(read(PASS, "verbatim"), found_text=PAGE, has_copy=False) == NotApprovable(
        ApprovalRefusal.NO_COPY
    )


# S25-a15: words that overlap a statement moderation hid are restored by moderation instead
# (`moderation restore`); words that overlap one removed for a legal reason never come back.
@pytest.mark.parametrize(
    ("reasons", "refusal"),
    [
        ((Overlap.REMOVED_LEGAL_OVERLAP,), ApprovalRefusal.REMOVED_LEGAL),
        ((Overlap.REMOVED_LEGAL_OVERLAP, Overlap.MODERATED_OVERLAP), ApprovalRefusal.REMOVED_LEGAL),
        ((Overlap.MODERATED_OVERLAP, Overlap.EXTENDS_PUBLIC), ApprovalRefusal.MODERATED),
    ],
)
def test_an_overlap_with_a_hidden_or_removed_statement_is_never_approved(
    reasons: tuple[Overlap, ...], refusal: ApprovalRefusal
) -> None:
    overlapping = CheckFound(CheckKind.DUPLICATE, REVIEW, "overlap", reasons)

    for findings, found_text, media, has_copy in (
        (replaced(read(PASS, "verbatim"), overlapping), PAGE, False, True),
        (replaced(read(ERROR, "paywalled"), overlapping), None, False, True),
        (
            (CheckFound(CheckKind.ASR_MATCH, REVIEW, "transcription_not_connected"), overlapping),
            None,
            True,
            False,
        ),
    ):
        assert basis(
            findings, found_text=found_text, media=media, has_copy=has_copy
        ) == NotApprovable(refusal)


@pytest.mark.parametrize(
    "reasons",
    [(Overlap.OTHER_PERSON,), (Overlap.EXTENDS_PUBLIC,), (Overlap.HELD_ENTRY,)],
)
def test_another_overlap_is_for_the_moderator_to_weigh(reasons: tuple[Overlap, ...]) -> None:
    findings = replaced(
        read(PASS, "verbatim"), CheckFound(CheckKind.DUPLICATE, REVIEW, "overlap", reasons)
    )

    assert basis(findings, found_text=PAGE) == Approvable(
        text=PAGE, from_page=True, needs=frozenset()
    )


# Review of S25a: X answered that the tweet is not shown (its answer is the copy): no words to
# compare, a source that could not be read, as a dead link.
def test_a_tweet_x_no_longer_shows_is_refused_as_a_source_that_could_not_be_read() -> None:
    gone = (
        CheckFound(CheckKind.SCHEMA_VALID, PASS, "valid"),
        CheckFound(CheckKind.URL_REACHABLE, FAIL, "tweet_not_found"),
        CheckFound(CheckKind.TEXT_MATCH, REVIEW, "tweet_unavailable"),
        CheckFound(CheckKind.SPEAKER_IDENTITY, REVIEW, "author_not_established"),
        CheckFound(CheckKind.PUBLIC_FIGURE, PASS, "active_person"),
        CheckFound(CheckKind.DUPLICATE, PASS, "no_duplicate"),
    )
    refused = replaced(gone, CheckFound(CheckKind.URL_REACHABLE, ERROR, "tweet_forbidden"))

    for findings in (gone, refused):
        assert basis(findings, has_copy=True) == NotApprovable(ApprovalRefusal.UNREACHABLE)


# Review of S25a: a copy kept, whose file can no longer be read (purged since, a folder of
# copies that is not the worker's, a restore without the copies), is not "no copy kept".
def test_a_copy_kept_but_gone_since_is_said_so() -> None:
    assert basis(read(REVIEW, "partial_sentence"), has_copy=False, copy_gone=True) == (
        NotApprovable(ApprovalRefusal.COPY_GONE)
    )
    assert basis(read(REVIEW, "partial_sentence"), has_copy=False) == NotApprovable(
        ApprovalRefusal.NO_COPY
    )
