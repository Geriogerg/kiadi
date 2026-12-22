# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices of content to review (roadmap S15). Synthetic text, fictional reporters."""

import base64
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from paroles.domain.enums import (
    Attestation,
    DecisionTarget,
    ModerationActionKind,
    ReplyCapacity,
    ReplyStatus,
    ReportCategory,
    ReportStatus,
    Visibility,
)
from paroles.domain.errors import InvalidCursorError, InvalidTransition, InvariantViolationError
from paroles.domain.ids import ModerationActionId, ReportId, StatementId, UserId, uuid7
from paroles.domain.moderation import (
    EXPLANATION_MAX_CHARS,
    EXPLANATION_MIN_CHARS,
    IDENTITY_REQUIRED,
    REASON_MAX_CHARS,
    DeskCursor,
    ModerationAction,
    Notice,
    ReplyEvent,
    ReplyRequest,
    ReportEvent,
    clean_means,
    clean_notice,
    clean_refusal_reason,
    clean_reply_request,
    names_a_notifier,
    reply_transition,
    report_transition,
    visibility_after,
)

EXPLANATION = "Cette phrase n'a pas été prononcée par la personne citée."
NAME = "Camille Exemple"
EMAIL = "camille@example.org"


def notice(**changes: Any) -> Notice:
    """A notice that needs no identity, with ``changes``."""
    fields: dict[str, Any] = {
        "category": ReportCategory.NOT_A_QUOTE,
        "explanation": EXPLANATION,
        "reporter_name": None,
        "reporter_email": None,
        "good_faith": True,
    }
    return clean_notice(**(fields | changes))


# S15-A1
def test_a_notice_needs_a_substantiated_explanation() -> None:
    assert notice(explanation=f"  {EXPLANATION}\n").explanation == EXPLANATION
    shortest, longest = "x" * EXPLANATION_MIN_CHARS, "x" * EXPLANATION_MAX_CHARS
    assert (EXPLANATION_MIN_CHARS, EXPLANATION_MAX_CHARS) == (20, 5000)
    assert notice(explanation=shortest).explanation == shortest
    assert notice(explanation=f"  {longest}  ").explanation == longest

    refused = [
        "",
        "Texte trop court.",
        "x" * (EXPLANATION_MIN_CHARS - 1) + "   ",  # 20 characters only with its spaces
        "y" * (EXPLANATION_MAX_CHARS + 1),
        "Texte témoin avec un caractère\u200binvisible dedans.",
        "Texte témoin dont le sens\u202eest inversé à la lecture.",
    ]
    for explanation in refused:
        with pytest.raises(InvariantViolationError) as error:
            notice(explanation=explanation)
        # The message names the rule, never what was written.
        assert "explanation" in str(error.value)
        assert explanation.strip()[:5] not in str(error.value) or not explanation.strip()


# S15-A2
@pytest.mark.parametrize("category", list(ReportCategory), ids=str)
def test_a_notice_of_illegal_content_needs_a_name_and_an_email(category: ReportCategory) -> None:
    illegal = {
        ReportCategory.DEFAMATION,
        ReportCategory.PRIVACY,
        ReportCategory.PRIVATE_PERSON,
        ReportCategory.COPYRIGHT,
        ReportCategory.FAKE_OR_DEEPFAKE,
        ReportCategory.OTHER_ILLEGAL,
    }
    assert illegal == IDENTITY_REQUIRED

    named = notice(category=category, reporter_name=f"  {NAME} ", reporter_email=f" {EMAIL}\n")
    assert (named.reporter_name, named.reporter_email) == (NAME, EMAIL)

    for name, email in [(None, None), (NAME, None), (None, EMAIL), ("  ", EMAIL), (NAME, " ")]:
        if category in illegal:
            with pytest.raises(InvariantViolationError, match="name and an e-mail"):
                notice(category=category, reporter_name=name, reporter_email=email)
        else:
            anonymous = notice(category=category, reporter_name=name, reporter_email=email)
            assert anonymous.reporter_name == (name.strip() or None if name else None)
            assert anonymous.reporter_email == (email.strip() or None if email else None)


@pytest.mark.parametrize(
    "email",
    [
        "camille",
        "camille@example",  # no dot in the domain
        "camille@@example.org",
        "camille@exemple@example.org",
        "@example.org",
        "camille@.org",
        "camille@example.",
        "camille exemple@example.org",
        "camille@example.org\ncc: autre@example.org",
        "c" * 243 + "@example.org",  # 255 characters
        "camille\u200b@example.org",
        # What a mail header reads as something else than this one address: its acknowledgment
        # would leave for other recipients.
        "root,camille@example.org",
        "postmaster,abuse,camille@example.org",
        "camille@example.org,",
        "camille;autre@example.org",
        "<camille@example.org>",
        "camille<autre@example.org>",
        "camille@example.org>",
        '"camille"@example.org',
        "(camille)autre@example.org",
        "groupe:camille@example.org;",
        "camille:autre@example.org",
        "camille\\@example.org",
        "camille@[example.org",
        "=?utf-8?q?autre?=@example.org",  # an encoded word: read as "autre@example.org"
        "camille@=?utf-8?b?eA==?=.org",
    ],
)
def test_a_malformed_address_is_refused_without_being_quoted(email: str) -> None:
    for category in (ReportCategory.DEFAMATION, ReportCategory.OTHER):
        with pytest.raises(InvariantViolationError) as error:
            notice(category=category, reporter_name=NAME, reporter_email=email)

        assert "e-mail" in str(error.value)
        assert "camille" not in str(error.value)
    assert len("c" * 242 + "@example.org") == 254
    assert notice(reporter_email="c" * 242 + "@example.org").reporter_email is not None
    for plain in ("camille.exemple+tri@sous-domaine.example.org", "c_e-1@example.org"):
        assert notice(reporter_email=plain).reporter_email == plain


@pytest.mark.parametrize("name", ["N" * 201, "Camille\u202e Exemple"])
def test_a_name_too_long_or_with_hidden_characters_is_refused(name: str) -> None:
    with pytest.raises(InvariantViolationError) as error:
        notice(reporter_name=name, reporter_email=EMAIL)

    assert "name" in str(error.value)
    assert name[:7] not in str(error.value)
    assert notice(reporter_name="N" * 200).reporter_name == "N" * 200


@pytest.mark.parametrize(
    "name",
    [
        "Camille Exemple\nStatus: published",
        "Camille Exemple\r\nStatus: published",
        "Camille\tExemple\u2028Status:\x0b\x1f published",
    ],
)
def test_a_name_holds_on_one_line(name: str) -> None:
    # A moderator reads the name on one line of a console: a line break in it would let who
    # sends it write lines of their own there (a status, a check of identity).
    one_line = "Camille Exemple Status: published"

    assert notice(reporter_name=name, reporter_email=EMAIL).reporter_name == one_line
    assert reply_request(requester_name=name).requester_name == one_line
    assert notice(reporter_name="  Camille   Exemple ").reporter_name == NAME
    # The bound is counted on what is kept.
    assert notice(reporter_name="N" * 100 + " \n " + "N" * 99).reporter_name is not None


# S15-A3
@pytest.mark.parametrize("category", [ReportCategory.OTHER, ReportCategory.DEFAMATION], ids=str)
def test_a_notice_needs_the_good_faith_declaration(category: ReportCategory) -> None:
    identity = {"category": category, "reporter_name": NAME, "reporter_email": EMAIL}
    assert notice(**identity, good_faith=True).category is category

    with pytest.raises(InvariantViolationError, match="good faith"):
        notice(**identity, good_faith=False)


FACTS = "Le compte rendu officiel attribue cette phrase à une autre personne."
GROUND = "Principe 1 du projet : uniquement les mots de la personne, avec leur source."


def action(**changes: Any) -> ModerationAction:
    """A decision to hide a statement, with ``changes``."""
    fields: dict[str, Any] = {
        "id": ModerationActionId(uuid7()),
        "target_type": DecisionTarget.STATEMENT,
        "target_id": StatementId(uuid7()),
        "action": ModerationActionKind.HIDE,
        "facts_and_circumstances": FACTS,
        "legal_or_policy_ground": GROUND,
        "decided_by": UserId(uuid7()),
    }
    return ModerationAction(**(fields | changes))


# S15-B1
@pytest.mark.parametrize("reason", ["facts_and_circumstances", "legal_or_policy_ground"])
def test_a_moderation_action_needs_its_facts_and_its_ground(reason: str) -> None:
    decided = action()
    assert (decided.facts_and_circumstances, decided.legal_or_policy_ground) == (FACTS, GROUND)
    assert decided.automated is False  # a person decides, and is named
    assert REASON_MAX_CHARS == 5000
    assert getattr(action(**{reason: "x" * REASON_MAX_CHARS}), reason) == "x" * REASON_MAX_CHARS

    for refused in ("", "   ", "\n\t", "Motif temoin. " + "y" * REASON_MAX_CHARS):
        with pytest.raises(InvariantViolationError) as error:
            action(**{reason: refused})
        # The message names the rule and the field, never what was written.
        assert reason in str(error.value)
        assert "temoin" not in str(error.value)


def test_a_moderation_action_is_never_automated() -> None:
    with pytest.raises(InvariantViolationError, match="automated"):
        action(automated=True)


# S25-a4: a decision names what it is about; what each kind of target allows; what a moderator
# attests goes with an approval only. S37: a batch, a contribution, is also withdrawn whole (a
# hide) and its withdrawal restored or kept on appeal.
_TAKEN_ON = {
    ModerationActionKind.HIDE: {DecisionTarget.STATEMENT, DecisionTarget.CONTRIBUTION},
    ModerationActionKind.RESTORE: {DecisionTarget.STATEMENT, DecisionTarget.CONTRIBUTION},
    ModerationActionKind.REMOVE_LEGAL: {DecisionTarget.STATEMENT},
    ModerationActionKind.UPHOLD: {DecisionTarget.STATEMENT, DecisionTarget.CONTRIBUTION},
    ModerationActionKind.APPROVE: {DecisionTarget.CONTRIBUTION},
    ModerationActionKind.REJECT: {DecisionTarget.CONTRIBUTION},
    ModerationActionKind.REJECT_REPORT: {DecisionTarget.REPORT},
}


@pytest.mark.parametrize(
    ("target", "kind"),
    [(target, kind) for kind, targets in _TAKEN_ON.items() for target in sorted(targets)],
)
def test_a_decision_names_its_target_and_keeps_both_reasons(
    target: DecisionTarget, kind: ModerationActionKind
) -> None:
    decided = action(target_type=target, action=kind, sent_to_author=True)

    assert (decided.target_type, decided.action, decided.sent_to_author) == (target, kind, True)
    assert decided.attestations == frozenset()
    for other in set(DecisionTarget) - _TAKEN_ON[kind]:
        with pytest.raises(InvariantViolationError, match=kind.value):
            action(target_type=other, action=kind)


def test_only_an_approval_carries_what_its_moderator_attests() -> None:
    attested = frozenset({Attestation.READ_AT_SOURCE, Attestation.PERSONS_WORDS})
    approval = action(
        target_type=DecisionTarget.CONTRIBUTION,
        action=ModerationActionKind.APPROVE,
        attestations=attested,
    )
    assert approval.attestations == attested
    assert action().sent_to_author is False  # a decision of S15 was not written to be sent

    with pytest.raises(InvariantViolationError, match="attest"):
        action(
            target_type=DecisionTarget.CONTRIBUTION,
            action=ModerationActionKind.REJECT,
            attestations=attested,
        )
    with pytest.raises(InvariantViolationError, match="report"):
        action(
            target_type=DecisionTarget.CONTRIBUTION,
            action=ModerationActionKind.REJECT,
            report_id=ReportId(uuid7()),
        )


# S15-B2
def test_report_status_follows_its_lifecycle() -> None:
    received, acknowledged, in_review, actioned, rejected = (
        ReportStatus.RECEIVED,
        ReportStatus.ACKNOWLEDGED,
        ReportStatus.IN_REVIEW,
        ReportStatus.ACTIONED,
        ReportStatus.REJECTED,
    )
    allowed = {
        (received, ReportEvent.ACKNOWLEDGE): acknowledged,
        (received, ReportEvent.REVIEW): in_review,
        (acknowledged, ReportEvent.REVIEW): in_review,
        (received, ReportEvent.ACTION): actioned,
        (acknowledged, ReportEvent.ACTION): actioned,
        (in_review, ReportEvent.ACTION): actioned,
        (received, ReportEvent.REJECT): rejected,
        (acknowledged, ReportEvent.REJECT): rejected,
        (in_review, ReportEvent.REJECT): rejected,
    }

    for status in ReportStatus:
        for event in ReportEvent:
            if (status, event) in allowed:
                assert report_transition(status, event) is allowed[(status, event)]
                continue
            with pytest.raises(InvalidTransition) as error:
                report_transition(status, event)
            assert (error.value.status, error.value.event) == (status, event)
    # A closed report never moves: a new decision needs a new report.
    for closed in (actioned, rejected):
        assert not any(status is closed for status, _ in allowed)


# S15-B3
def test_each_action_gives_the_visibility_it_allows() -> None:
    hide, restore, remove_legal = (
        ModerationActionKind.HIDE,
        ModerationActionKind.RESTORE,
        ModerationActionKind.REMOVE_LEGAL,
    )
    allowed = {
        (hide, Visibility.PUBLIC): Visibility.HIDDEN_MODERATED,
        (restore, Visibility.HIDDEN_MODERATED): Visibility.PUBLIC,
        (remove_legal, Visibility.PUBLIC): Visibility.REMOVED_LEGAL,
        (remove_legal, Visibility.HIDDEN_MODERATED): Visibility.REMOVED_LEGAL,
    }

    for action_kind in ModerationActionKind:
        for current in Visibility:
            if (action_kind, current) in allowed:
                assert visibility_after(action_kind, current) is allowed[(action_kind, current)]
                continue
            # Among them: hiding twice, restoring a legal removal or what was never published,
            # and the two actions that are not available yet (relabel, correct_attribution).
            with pytest.raises(InvalidTransition) as error:
                visibility_after(action_kind, current)
            assert (error.value.status, error.value.event) == (current, action_kind)
    assert len(allowed) == 4


REPLY = "Je conteste cette présentation : la phrase citée répondait à une autre question."


def reply_request(**changes: Any) -> ReplyRequest:
    """A request for a right of reply by the person, bounded to 5 000 characters, with
    ``changes``."""
    fields: dict[str, Any] = {
        "requester_name": NAME,
        "requester_capacity": ReplyCapacity.PERSON,
        "requester_email": EMAIL,
        "text": REPLY,
        "max_chars": 5000,
    }
    return clean_reply_request(**(fields | changes))


def refused_reply(rule: str, **changes: Any) -> str:
    """The message of the refusal of a request with ``changes``: it names ``rule``."""
    with pytest.raises(InvariantViolationError, match=rule) as error:
        reply_request(**changes)
    message = str(error.value)
    # The message names the rule, never what was sent.
    for written in ("conteste", "Camille", "camille", "example.org"):
        assert written not in message
    return message


# S15-C1
def test_a_reply_request_needs_a_name_a_capacity_an_email_and_a_bounded_text() -> None:
    cleaned = reply_request(
        requester_name=f"  {NAME} ", requester_email=f" {EMAIL}\n", text=f"\n {REPLY}  "
    )
    assert cleaned == ReplyRequest(
        requester_name=NAME,
        requester_capacity=ReplyCapacity.PERSON,
        requester_email=EMAIL,
        text=REPLY,
    )
    # The lines of a reply are kept: only its ends are trimmed.
    assert reply_request(text="Premier point.\n\nSecond point.").text.count("\n") == 2

    # Who asks is named, and can be answered.
    for name in ("", "   ", None):
        refused_reply("name", requester_name=name)
    refused_reply("name", requester_name="N" * 201)
    refused_reply("name", requester_name="Camille\u202e Exemple")
    assert reply_request(requester_name="N" * 200).requester_name == "N" * 200
    for email in ("", "  ", None):
        refused_reply("e-mail", requester_email=email)
    # The address follows the rule of the notices: nothing a mail header reads as several.
    for email in ("camille@example", "root,camille@example.org", "<camille@example.org>"):
        refused_reply("e-mail", requester_email=email)

    # The person the statement is attributed to, or someone who acts for them: nothing else.
    for capacity in ReplyCapacity:
        assert reply_request(requester_capacity=capacity).requester_capacity is capacity
    for capacity in (None, "", "journalist"):
        refused_reply("capacity", requester_capacity=capacity)

    for text in ("", "  \n "):
        refused_reply("text", text=text)
    refused_reply("text", text="Je conteste\u200b cette présentation.")
    refused_reply("text", text="Je conteste\u202e cette présentation.")
    # The bound is the caller's (a setting: the legal one is to be confirmed).
    assert reply_request(text=f"  {'x' * 5000}  ").text == "x" * 5000
    assert "5000" in refused_reply("text", text="x" * 5001)
    assert reply_request(text="x" * 12, max_chars=12).text == "x" * 12
    assert "12" in refused_reply("text", text="x" * 13, max_chars=12)
    assert reply_request(text="x", max_chars=1).text == "x"


# S15-C2
def test_reply_status_follows_its_lifecycle() -> None:
    received, verified, published, refused = (
        ReplyStatus.RECEIVED,
        ReplyStatus.VERIFIED,
        ReplyStatus.PUBLISHED,
        ReplyStatus.REFUSED,
    )
    allowed = {
        (received, ReplyEvent.VERIFY): verified,
        (verified, ReplyEvent.PUBLISH): published,
        (received, ReplyEvent.REFUSE): refused,
        (verified, ReplyEvent.REFUSE): refused,
    }

    for status in ReplyStatus:
        for event in ReplyEvent:
            if (status, event) in allowed:
                assert reply_transition(status, event) is allowed[(status, event)]
                continue
            # Among them: publishing a reply whose sender nobody checked.
            with pytest.raises(InvalidTransition) as error:
                reply_transition(status, event)
            assert (error.value.status, error.value.event) == (status, event)
    with pytest.raises(InvalidTransition):
        reply_transition(received, ReplyEvent.PUBLISH)
    # A published or refused reply never moves.
    for closed in (published, refused):
        assert not any(status is closed for status, _ in allowed)

    # A refusal holds its reason.
    reason = "Motif temoin : la demande ne vient pas de la personne citee."
    assert clean_refusal_reason(f"  {reason}\n") == reason
    assert clean_refusal_reason("x" * REASON_MAX_CHARS) == "x" * REASON_MAX_CHARS
    for blank_or_long in ("", "  \n", "Motif temoin. " + "y" * REASON_MAX_CHARS):
        with pytest.raises(InvariantViolationError, match="reason") as refusal:
            clean_refusal_reason(blank_or_long)
        assert "temoin" not in str(refusal.value)


def test_the_means_of_an_identity_check_are_given_and_bounded() -> None:
    means = "Moyen temoin : rappel au numero du secretariat de la personne citee."

    assert clean_means(f"  {means}\n") == means
    assert clean_means("x" * REASON_MAX_CHARS) == "x" * REASON_MAX_CHARS
    for blank_or_long in ("", "  \n", "Moyen temoin. " + "y" * REASON_MAX_CHARS):
        with pytest.raises(InvariantViolationError, match="means") as refusal:
            clean_means(blank_or_long)
        # The message names the rule, never what the moderator wrote.
        assert "temoin" not in str(refusal.value)


# S15 review: a moderator reads the explanation of a notice and the text of a reply on a
# console. A carriage return would let who wrote them overwrite the start of a line there,
# and the other controls a console acts on have no place in a text: the line breaks of any
# system become "\n", the rest is refused.
def test_free_text_keeps_only_the_line_breaks_and_tabs_a_reader_sees() -> None:
    typed = f"{EXPLANATION}\r\nSecond point.\rTroisième\tpoint."
    kept = f"{EXPLANATION}\nSecond point.\nTroisième\tpoint."
    assert notice(explanation=typed).explanation == kept
    assert reply_request(text=typed).text == kept
    # A no-break space is French typography, not a control.
    no_break_space = chr(0x00A0)
    assert notice(explanation=f"{EXPLANATION}{no_break_space}!").explanation[-2] == no_break_space

    # Vertical tab, form feed, the four separators, next line, line and paragraph separators.
    for control in map(chr, (0x0B, 0x0C, 0x1C, 0x1D, 0x1E, 0x1F, 0x85, 0x2028, 0x2029)):
        with pytest.raises(InvariantViolationError, match="explanation"):
            notice(explanation=f"{EXPLANATION}{control}Suite du texte.")
        with pytest.raises(InvariantViolationError, match="reply"):
            reply_request(text=f"{EXPLANATION}{control}Suite du texte.")


def test_a_desk_cursor_reads_back_only_what_it_wrote() -> None:
    cursor = DeskCursor(1, datetime(2026, 12, 21, 10, 30, tzinfo=UTC), uuid7())

    token = cursor.encode()

    assert DeskCursor.decode(token) == cursor
    assert token.isascii()
    assert not {"=", "/", "+"} & set(token)
    forged = [
        "",
        "x" * 201,
        "not base64!",
        base64.urlsafe_b64encode(b"[1, 2]").decode(),
        _cursor({"r": 1, "t": "2026-12-21T10:30:00", "i": str(uuid7())}),  # no time zone
        _cursor({"r": "1", "t": "2026-12-21T10:30:00+00:00", "i": str(uuid7())}),
        _cursor({"r": True, "t": "2026-12-21T10:30:00+00:00", "i": str(uuid7())}),
        _cursor({"r": 1, "t": "2026-12-21T10:30:00+00:00", "i": "not-a-uuid"}),
        _cursor({"r": 1, "t": "2026-12-21T10:30:00+00:00"}),
    ]
    for value in forged:
        with pytest.raises(InvalidCursorError) as refused:
            DeskCursor.decode(value)
        assert value not in str(refused.value) or not value


def _cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


# Review of S25c-1: a notifier's name is looked for as whole words, whatever the case and the
# accents, never inside another word ("Ali" is no part of "alinéa" or "réalité"); an address
# anywhere in the reasons.
@pytest.mark.parametrize(
    ("reason", "names", "addresses", "named"),
    [
        ("Article 6, alinéa 2 des CGU.", ["Ali"], [], False),
        ("La réalité des faits, de qualité.", ["Ali"], [], False),
        ("Signalé par ali.", ["Ali"], [], True),
        ("Selon ELODIE   exemple, les mots sont d'un autre.", ["Élodie Exemple"], [], True),
        ("Selon Élodie-Exemple.", ["Elodie Exemple"], [], True),
        ("Selon Élodie seulement.", ["Élodie Exemple"], [], False),
        ("Voir (camille@example.org).", [], ["Camille@Example.org"], True),
        ("Voir le message reçu.", [None, " "], [" "], False),
    ],
)
def test_a_notifier_name_is_looked_for_as_whole_words(
    reason: str, names: list[str | None], addresses: list[str], *, named: bool
) -> None:
    assert names_a_notifier(("Faits.", reason), names=names, addresses=addresses) is named
