# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.contribution import (
    TERMINAL_STATUSES,
    TRANSITIONS,
    ContributionEvent,
    allowed_events,
    transition,
)
from paroles.domain.entities import Contribution
from paroles.domain.enums import ContributionKind as K
from paroles.domain.enums import ContributionStatus as S
from paroles.domain.errors import DomainError, InvalidTransition
from paroles.domain.ids import ContributionId, UserId

E = ContributionEvent

# The diagram of docs/03-architecture.md §3.6, written out independently of the implementation.
EXPECTED = {
    (S.SUBMITTED, E.START_AUTO_CHECKS): S.AUTO_CHECKING,
    (S.SUBMITTED, E.WITHDRAW): S.WITHDRAWN,
    (S.AUTO_CHECKING, E.AUTO_REJECT): S.AUTO_REJECTED,
    (S.AUTO_CHECKING, E.AUTO_PUBLISH): S.PUBLISHED,
    (S.AUTO_CHECKING, E.SEND_TO_REVIEW): S.AWAITING_REVIEW,
    (S.AWAITING_REVIEW, E.APPROVE): S.PUBLISHED,
    (S.AWAITING_REVIEW, E.REJECT): S.REJECTED,
    (S.AWAITING_REVIEW, E.WITHDRAW): S.WITHDRAWN,  # S25: its contributor takes it back
    (S.PUBLISHED, E.DISPUTE): S.UNDER_DISPUTE,
    (S.UNDER_DISPUTE, E.DISMISS_DISPUTE): S.PUBLISHED,
    (S.UNDER_DISPUTE, E.HIDE): S.HIDDEN_MODERATED,
    # S25c: its contributor appeals a moderator's refusal, which a moderator decides again.
    (S.REJECTED, E.APPEAL): S.AWAITING_REVIEW,
}

# S25 (ADR-0036): a person proposal waits for a moderator from the start (nothing checks it on
# its own), who accepts or refuses it. No other kind is decided before its automatic checks.
PERSON_DECISIONS = {
    (S.SUBMITTED, E.APPROVE): S.PUBLISHED,
    (S.SUBMITTED, E.REJECT): S.REJECTED,
    (S.REJECTED, E.APPEAL): S.SUBMITTED,  # S25c: proposed again, to a moderator
}

statuses = st.sampled_from(list(S))
events = st.sampled_from(list(E))
kinds = st.sampled_from(list(K))


def test_transition_table_matches_the_documented_diagram() -> None:
    assert dict(TRANSITIONS) == EXPECTED


@given(status=statuses, event=events)
def test_every_pair_either_follows_the_diagram_or_raises(status: S, event: E) -> None:
    if (status, event) in EXPECTED:
        assert transition(status, event) is EXPECTED[(status, event)]
    else:
        with pytest.raises(InvalidTransition) as raised:
            transition(status, event)
        assert raised.value.status is status
        assert raised.value.event is event
        assert isinstance(raised.value, DomainError)


@given(status=statuses)
def test_allowed_events_are_exactly_the_ones_that_do_not_raise(status: S) -> None:
    accepted = set()
    for event in E:
        try:
            transition(status, event)
        except InvalidTransition:
            continue
        accepted.add(event)

    assert allowed_events(status) == accepted


@given(event=events)
def test_terminal_statuses_accept_no_event(event: E) -> None:
    for status in TERMINAL_STATUSES:
        with pytest.raises(InvalidTransition):
            transition(status, event)


def test_terminal_statuses_are_the_ones_without_outgoing_transition() -> None:
    with_outgoing = {status for status, _ in EXPECTED}

    assert set(S) - with_outgoing == TERMINAL_STATUSES
    # A moderator's refusal is not final: it may be appealed (S25c). An automatic one is.
    assert {S.AUTO_REJECTED, S.WITHDRAWN, S.HIDDEN_MODERATED} == TERMINAL_STATUSES


def test_every_status_is_reachable_from_submitted() -> None:
    reached = {S.SUBMITTED}
    frontier = [S.SUBMITTED]
    while frontier:
        current = frontier.pop()
        for event in allowed_events(current):
            target = transition(current, event)
            if target not in reached:
                reached.add(target)
                frontier.append(target)

    assert reached == set(S)


@pytest.mark.parametrize("kind", list(K))
def test_a_person_proposal_is_decided_by_a_person_only(kind: K) -> None:
    expected = {**EXPECTED, **PERSON_DECISIONS} if kind is K.ADD_PERSON else EXPECTED
    proposal = Contribution(
        id=ContributionId(uuid4()),
        contributor_id=UserId(uuid4()),
        kind=kind,
        payload={},
        created_at=datetime(2026, 12, 20, tzinfo=UTC),
        target_type="statement" if kind is not K.ADD_PERSON else None,
        target_id=uuid4() if kind is not K.ADD_PERSON else None,
    )

    for status in S:
        for event in E:
            if (status, event) in expected:
                assert transition(status, event, kind=kind) is expected[(status, event)]
            else:
                with pytest.raises(InvalidTransition):
                    transition(status, event, kind=kind)
        assert allowed_events(status, kind=kind) == {e for (s, e) in expected if s is status}
    for event, reached in ((E.APPROVE, S.PUBLISHED), (E.REJECT, S.REJECTED)):
        if kind is K.ADD_PERSON:
            assert proposal.apply(event).status is reached
        else:
            with pytest.raises(InvalidTransition):
                proposal.apply(event)


@pytest.mark.parametrize(
    ("kind", "reopened"),
    [(K.ADD_STATEMENT, S.AWAITING_REVIEW), (K.ADD_PERSON, S.SUBMITTED)],
)
def test_a_refused_contribution_appealed_waits_for_a_moderator_again(kind: K, reopened: S) -> None:
    assert transition(S.REJECTED, E.APPEAL, kind=kind) is reopened
    # Reopened, it is decided again like any held item: approved, or refused once more.
    assert {E.APPROVE, E.REJECT} <= allowed_events(reopened, kind=kind)
    # Only a moderator's refusal is appealed: an automatic one, a withdrawn or a published
    # contribution is not.
    for status in (S.AUTO_REJECTED, S.WITHDRAWN, S.PUBLISHED, S.AWAITING_REVIEW):
        with pytest.raises(InvalidTransition):
            transition(status, E.APPEAL, kind=kind)


@given(kind=kinds, sequence=st.lists(events, max_size=30))
def test_any_event_sequence_keeps_the_status_consistent(kind: K, sequence: list[E]) -> None:
    status = S.SUBMITTED
    checked = False
    published_before = False
    for event in sequence:
        try:
            status = transition(status, event, kind=kind)
        except InvalidTransition:
            continue
        checked = checked or status is S.AUTO_CHECKING
        # Nothing reaches publication without going through the automatic checks, but a person
        # proposal a moderator accepts (S25).
        if status is S.PUBLISHED and not published_before:
            assert checked or (kind is K.ADD_PERSON and event is E.APPROVE)
            published_before = True
        # A withdrawn contribution was never published: it is taken back before its checks or
        # while it waits for a moderator (S25), never once decided.
        if status is S.WITHDRAWN:
            assert not published_before
