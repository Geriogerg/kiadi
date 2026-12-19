# SPDX-License-Identifier: AGPL-3.0-or-later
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
from paroles.domain.enums import ContributionStatus as S
from paroles.domain.errors import DomainError, InvalidTransition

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
}

statuses = st.sampled_from(list(S))
events = st.sampled_from(list(E))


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
    assert {S.AUTO_REJECTED, S.REJECTED, S.WITHDRAWN, S.HIDDEN_MODERATED} == TERMINAL_STATUSES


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


@given(sequence=st.lists(events, max_size=30))
def test_any_event_sequence_keeps_the_status_consistent(sequence: list[E]) -> None:
    status = S.SUBMITTED
    published_before = False
    for event in sequence:
        try:
            status = transition(status, event)
        except InvalidTransition:
            continue
        # Nothing reaches publication without going through the automatic checks.
        if status is S.PUBLISHED and not published_before:
            assert event in {E.AUTO_PUBLISH, E.APPROVE}
            published_before = True
        # A withdrawn contribution was never published: it is taken back before its checks or
        # while it waits for a moderator (S25), never once decided.
        if status is S.WITHDRAWN:
            assert not published_before
