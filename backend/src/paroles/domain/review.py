# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a moderator's approval of a held contribution publishes (roadmap S25, ADR-0036).
Pure, no I/O.

The checks are run again on the kept copy of the source when a moderator looks; their findings
decide what an approval may publish, and what the moderator must attest for it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from paroles.domain.duplicates import Overlap
from paroles.domain.enums import Attestation, CheckKind, CheckResult


@dataclass(frozen=True, slots=True)
class CheckFound:
    """What one check found, as the approval reads it: its fixed ``code``, for the words' check
    the other codes it found (``also``), for the duplicate check its internal reasons."""

    kind: CheckKind
    result: CheckResult
    code: str
    reasons: tuple[Overlap, ...] = ()
    also: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Approvable:
    """An approval publishes ``text``: the page's own characters (``from_page``) or the
    contributor's words, once the moderator attests what ``needs`` says."""

    text: str
    from_page: bool
    needs: frozenset[Attestation]


class ApprovalRefusal(StrEnum):
    """Why an approval cannot publish the contribution, in the order they are decided."""

    REMOVED_LEGAL = "removed_legal"
    MODERATED = "moderated"
    REFUSED_CHECK = "refused_check"
    UNREACHABLE = "unreachable"
    NO_COPY = "no_copy"
    COPY_GONE = "copy_gone"  # kept, but its file can no longer be read
    TRY_AGAIN = "try_again"
    CONTRADICTED = "contradicted"
    NOT_THE_PERSONS_WORDS = "not_the_persons_words"
    WORDS_DIFFER = "words_differ"


@dataclass(frozen=True, slots=True)
class NotApprovable:
    """An approval cannot publish the contribution, for ``refusal``."""

    refusal: ApprovalRefusal


# The copy could not show the words: a paywall, a page that could not be read or showed no
# words (a tweet's picture), a page read only in part, words found only outside its article.
_COPY_SILENT = frozenset(
    {"paywalled", "unreadable", "no_text", "not_found_partial_page", "outside_article"}
)
# Words found on the copy, but with someone else's in them: a journalist's incise or words
# between two quotations, an interviewer's question.
_OTHERS_WORDS = frozenset({"incise", "across_quotations", "question_turn"})
# Words found on the copy that need the moderator to attest they are the person's: outside
# quotation marks, quoted by a tweet; a tweet's account that is not a checked one.
_PERSONS_WORDS_NEEDED = frozenset({"outside_quotation_marks", "quoted_in_tweet"})
_UNCHECKED_ACCOUNTS = frozenset({"wikidata_account", "other_account"})
_RETWEET = "retweet"
# X answered that it shows no such tweet: its answer is the copy, without words.
_TWEET_GONE = "tweet_unavailable"
# A failure of one of these refuses (as the worker refuses, domain/contribution.py).
_REFUSAL_CHECKS = frozenset({CheckKind.SCHEMA_VALID, CheckKind.PUBLIC_FIGURE, CheckKind.DUPLICATE})


def approval_basis(
    findings: Sequence[CheckFound],
    *,
    found_text: str | None,
    typed_text: str,
    media: bool,
    has_copy: bool,
    copy_gone: bool = False,
) -> Approvable | NotApprovable:
    """What an approval of the contribution whose checks found ``findings`` publishes, or why
    none can (the first reason of :class:`ApprovalRefusal` that applies).

    ``found_text`` is the page's own characters of the words when they were found on the copy;
    ``typed_text`` the words as the contributor typed them; ``media`` whether the source is an
    audio or a video; ``has_copy`` whether a copy of the source was kept and can be read;
    ``copy_gone`` whether one was kept, but its file can no longer be read.
    """
    refused = _refused(findings)
    if refused is not None:
        return NotApprovable(refused)
    by_kind = {finding.kind: finding for finding in findings}
    speaker = by_kind.get(CheckKind.SPEAKER_IDENTITY)
    unchecked = speaker is not None and speaker.code in _UNCHECKED_ACCOUNTS
    persons_words = frozenset({Attestation.PERSONS_WORDS}) if unchecked else frozenset()
    if media:
        # Heard by the moderator at the moment the contribution gives, until transcription.
        return _contributors(typed_text)
    if copy_gone:
        return NotApprovable(ApprovalRefusal.COPY_GONE)
    text = by_kind.get(CheckKind.TEXT_MATCH)
    if not has_copy or text is None:
        reached = by_kind.get(CheckKind.URL_REACHABLE)
        gone = reached is not None and reached.result is CheckResult.FAIL
        return NotApprovable(ApprovalRefusal.UNREACHABLE if gone else ApprovalRefusal.NO_COPY)
    if speaker is not None and speaker.code == _RETWEET and text.result is not CheckResult.FAIL:
        return NotApprovable(ApprovalRefusal.NOT_THE_PERSONS_WORDS)
    return _on_the_copy(text, found_text, typed_text, persons_words)


def _refused(findings: Sequence[CheckFound]) -> ApprovalRefusal | None:
    """A reason no reading of the copy lifts: an overlap with a statement moderation hid or
    removed, a check that refuses."""
    reasons = {reason for finding in findings for reason in finding.reasons}
    if Overlap.REMOVED_LEGAL_OVERLAP in reasons:
        return ApprovalRefusal.REMOVED_LEGAL
    if Overlap.MODERATED_OVERLAP in reasons:
        return ApprovalRefusal.MODERATED  # `moderation restore` brings it back instead
    if any(f.kind in _REFUSAL_CHECKS and f.result is CheckResult.FAIL for f in findings):
        return ApprovalRefusal.REFUSED_CHECK
    return None


def _on_the_copy(
    text: CheckFound,
    found_text: str | None,
    typed_text: str,
    persons_words: frozenset[Attestation],
) -> Approvable | NotApprovable:
    """What the copy shows of the words: the page's, the contributor's, or a refusal."""
    if text.result is CheckResult.ERROR and text.code not in _COPY_SILENT:
        return NotApprovable(ApprovalRefusal.TRY_AGAIN)
    if text.result is CheckResult.FAIL:
        return NotApprovable(ApprovalRefusal.CONTRADICTED)
    if found_text is None:
        return _without_the_pages_words(text, typed_text)
    codes = {text.code, *text.also}  # a cut quote may also be outside quotation marks
    if codes & _OTHERS_WORDS:
        return NotApprovable(ApprovalRefusal.NOT_THE_PERSONS_WORDS)
    if codes & _PERSONS_WORDS_NEEDED:
        persons_words = frozenset({Attestation.PERSONS_WORDS})
    return Approvable(text=found_text, from_page=True, needs=persons_words)


def _without_the_pages_words(text: CheckFound, typed_text: str) -> Approvable | NotApprovable:
    """The copy gives no words of the page: the contributor's, read at the source, when it
    could not show them; none when X showed no tweet, or when the words differ."""
    if text.code in _COPY_SILENT:
        return _contributors(typed_text)
    if text.code == _TWEET_GONE:
        return NotApprovable(ApprovalRefusal.UNREACHABLE)
    return NotApprovable(ApprovalRefusal.WORDS_DIFFER)


def _contributors(typed_text: str) -> Approvable:
    """The contributor's words, which the moderator read or heard at the source: no check read
    them there, so the moderator attests both that they are there as typed and that they are the
    person's (between quotation marks, in the person's voice)."""
    return Approvable(
        text=typed_text,
        from_page=False,
        needs=frozenset({Attestation.READ_AT_SOURCE, Attestation.PERSONS_WORDS}),
    )
