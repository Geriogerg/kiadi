# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appeals of a moderator's decision (S25c, ADR-0036)."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from paroles.domain.appeal import (
    APPEALABLE,
    EXPLANATION_MAX_CHARS,
    Appeal,
    appeal_deadline,
    appealable,
    clean_explanation,
    last_day,
)
from paroles.domain.enums import AppealStatus, DecisionTarget, ModerationActionKind
from paroles.domain.errors import AppealRefusal, InvalidTransition, InvariantViolationError
from paroles.domain.ids import AppealId, ContributionId, ModerationActionId, UserId, uuid7
from paroles.domain.moderation import APPEAL_WINDOW_MONTHS, DECISIONS_ON, ModerationAction

K = ModerationActionKind
PARIS = ZoneInfo("Europe/Paris")
DECIDED = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def decision(
    action: K = K.REJECT,
    target: DecisionTarget = DecisionTarget.CONTRIBUTION,
    *,
    created_at: datetime = DECIDED,
) -> ModerationAction:
    return ModerationAction(
        id=ModerationActionId(uuid7()),
        target_type=target,
        target_id=uuid7(),
        action=action,
        facts_and_circumstances="Les mots ne figurent pas dans la source.",
        legal_or_policy_ground="Règles de contribution, point 2.",
        decided_by=UserId(uuid7()),
        created_at=created_at,
    )


def an_appeal(of: ModerationAction) -> Appeal:
    return Appeal(
        id=AppealId(uuid7()),
        decision_id=of.id,
        contribution_id=ContributionId(uuid7()),
        appellant_id=UserId(uuid7()),
        explanation="La source a été corrigée depuis : les mots y sont.",
        created_at=DECIDED + timedelta(days=1),
    )


def test_an_explanation_is_trimmed_bounded_and_free_of_hidden_characters() -> None:
    assert clean_explanation("  Les mots y sont.\r\nRelisez la page.  ") == (
        "Les mots y sont.\nRelisez la page."
    )
    assert clean_explanation("a" * EXPLANATION_MAX_CHARS) == "a" * EXPLANATION_MAX_CHARS
    assert EXPLANATION_MAX_CHARS == 2000

    secret = "SECRET-WORDS"
    for sent in (
        "   \n\t ",
        "a" * (EXPLANATION_MAX_CHARS + 1),
        f"{secret}\u200b",  # zero width space
        f"{secret}\x1b[2J",  # a console control
        f"{secret}\u2028",  # a line separator
    ):
        with pytest.raises(InvariantViolationError) as refused:
            clean_explanation(sent)
        assert secret not in str(refused.value)


@pytest.mark.parametrize(
    ("decided_at", "day"),
    [
        (datetime(2026, 12, 21, 10, 0, tzinfo=UTC), date(2027, 6, 21)),
        # A short month ends the window on its last day.
        (datetime(2026, 8, 31, 10, 0, tzinfo=UTC), date(2027, 2, 28)),
        (datetime(2027, 8, 31, 10, 0, tzinfo=UTC), date(2028, 2, 29)),
        # 23:30 in Paris is still the 21st in UTC: the window counts UTC days.
        (datetime(2026, 12, 21, 23, 30, tzinfo=PARIS), date(2027, 6, 21)),
    ],
)
def test_the_last_day_to_appeal_is_the_utc_day_six_months_after_the_decision_and_ends_with_it(
    decided_at: datetime, day: date
) -> None:
    assert APPEAL_WINDOW_MONTHS == 6
    assert last_day(decided_at) == day
    deadline = appeal_deadline(decided_at)
    assert deadline == datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)
    # The end of that UTC day is never before the end of the same day in Paris.
    end_in_paris = datetime(day.year, day.month, day.day, tzinfo=PARIS) + timedelta(days=1)
    assert deadline >= end_in_paris
    with pytest.raises(InvariantViolationError):
        last_day(decided_at.replace(tzinfo=None))


@pytest.mark.parametrize(
    ("action", "target"),
    [
        (K.APPROVE, DecisionTarget.CONTRIBUTION),
        (K.RESTORE, DecisionTarget.CONTRIBUTION),
        (K.UPHOLD, DecisionTarget.CONTRIBUTION),
        (K.RESTORE, DecisionTarget.STATEMENT),
        (K.UPHOLD, DecisionTarget.STATEMENT),
        (K.REMOVE_LEGAL, DecisionTarget.STATEMENT),
        (K.REJECT_REPORT, DecisionTarget.REPORT),
    ],
)
def test_only_a_persons_refusal_or_hide_of_the_contributors_content_is_appealable(
    action: K, target: DecisionTarget
) -> None:
    assert {
        (DecisionTarget.CONTRIBUTION, K.REJECT),
        (DecisionTarget.CONTRIBUTION, K.HIDE),  # a batch withdrawn whole (S37)
        (DecisionTarget.STATEMENT, K.HIDE),
    } == APPEALABLE
    now = DECIDED + timedelta(days=1)
    for kept in (decision(K.REJECT), decision(K.HIDE, DecisionTarget.STATEMENT)):
        assert (
            appealable(kept, shown=kept.id, now=now, appealed=False, answers_an_appeal=False)
            is None
        )
    other = decision(action, target)
    assert (
        appealable(other, shown=other.id, now=now, appealed=False, answers_an_appeal=False)
        is AppealRefusal.NOT_APPEALABLE
    )


def test_an_appeal_comes_once_in_time_against_the_decision_shown_never_against_an_appeals_answer() -> (  # noqa: E501
    None
):
    refusal = decision(K.REJECT)
    deadline = appeal_deadline(DECIDED)

    def why(**changes: object) -> AppealRefusal | None:
        asked: dict[str, object] = {
            "shown": refusal.id,
            "now": deadline - timedelta(microseconds=1),
            "appealed": False,
            "answers_an_appeal": False,
            **changes,
        }
        return appealable(refusal, **asked)  # type: ignore[arg-type]  # keywords built above

    assert why() is None
    assert why(now=deadline) is AppealRefusal.TOO_LATE
    assert why(appealed=True) is AppealRefusal.ALREADY_APPEALED
    assert why(shown=ModerationActionId(uuid7())) is AppealRefusal.CHANGED
    # The answer to an appeal is final, whatever its kind: a refusal kept on appeal, or a hide
    # kept (an uphold).
    assert why(answers_an_appeal=True) is AppealRefusal.FINAL
    upheld = decision(K.UPHOLD, DecisionTarget.STATEMENT)
    assert (
        appealable(
            upheld,
            shown=upheld.id,
            now=DECIDED + timedelta(days=1),
            appealed=False,
            answers_an_appeal=True,
        )
        is AppealRefusal.FINAL
    )
    # A page that shows another decision than the one in force is told so first.
    assert why(shown=ModerationActionId(uuid7()), now=deadline) is AppealRefusal.CHANGED
    with pytest.raises(InvariantViolationError):
        appealable(
            replace(refusal, created_at=None),
            shown=refusal.id,
            now=DECIDED,
            appealed=False,
            answers_an_appeal=False,
        )


@pytest.mark.parametrize(
    ("answer", "target", "status"),
    [
        (K.APPROVE, DecisionTarget.CONTRIBUTION, AppealStatus.REVERSED),
        (K.RESTORE, DecisionTarget.STATEMENT, AppealStatus.REVERSED),
        (K.REJECT, DecisionTarget.CONTRIBUTION, AppealStatus.UPHELD),
        (K.UPHOLD, DecisionTarget.STATEMENT, AppealStatus.UPHELD),
        (K.REMOVE_LEGAL, DecisionTarget.STATEMENT, AppealStatus.UPHELD),
    ],
)
def test_an_appeal_is_reversed_or_upheld_by_its_answer_and_then_never_moves(
    answer: K, target: DecisionTarget, status: AppealStatus
) -> None:
    appealed = decision(K.REJECT if target is DecisionTarget.CONTRIBUTION else K.HIDE, target)
    appeal = an_appeal(appealed)
    assert appeal.status is AppealStatus.OPEN
    at = DECIDED + timedelta(days=3)
    reply = decision(answer, target, created_at=at)

    closed = appeal.close(reply, at=at)

    assert (closed.status, closed.outcome_id, closed.decided_at) == (status, reply.id, at)
    assert appeal.status is AppealStatus.OPEN  # frozen: a copy changed
    for later in (
        lambda: closed.close(decision(answer, target), at=at),
        lambda: closed.withdraw(at=at),
    ):
        with pytest.raises(InvalidTransition):
            later()
    # Nothing but a decision on the same kind of target answers it, and never the decision
    # it contests.
    for wrong in (
        decision(K.HIDE, DecisionTarget.STATEMENT),
        decision(K.REJECT_REPORT, DecisionTarget.REPORT),
        appealed,
    ):
        with pytest.raises(InvariantViolationError):
            appeal.close(wrong, at=at)

    withdrawn = appeal.withdraw(at=at)
    assert (withdrawn.status, withdrawn.outcome_id, withdrawn.decided_at) == (
        AppealStatus.WITHDRAWN,
        None,
        at,
    )


def test_batch_decisions_are_the_ones_a_batch_takes() -> None:
    # S37: a batch is accepted or refused whole; accepted, the moderation withdraws it whole
    # (a hide of the batch), and answers an appeal of that withdrawal by a restore or an uphold.
    assert DECISIONS_ON[DecisionTarget.CONTRIBUTION] == {
        K.APPROVE,
        K.REJECT,
        K.HIDE,
        K.RESTORE,
        K.UPHOLD,
    }
    withdrawal = decision(K.HIDE)
    now = DECIDED + timedelta(days=1)
    shown = withdrawal.id
    assert (
        appealable(withdrawal, shown=shown, now=now, appealed=False, answers_an_appeal=False)
        is None
    )
