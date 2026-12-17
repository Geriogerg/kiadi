# SPDX-License-Identifier: AGPL-3.0-or-later
"""A new account and a regular one (ADR-0009, ADR-0034 point 5)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from paroles.domain.contributor_tier import (
    ContributorRecord,
    ContributorTier,
    TierRule,
    contributor_tier,
)
from paroles.domain.enums import UserKind
from paroles.domain.errors import InvariantViolationError

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
RULE = TierRule(min_age_days=30, min_published=10, clean_days=90)
DAY = timedelta(days=1)
SECOND = timedelta(seconds=1)

# An account that meets every condition, just: each case changes one thing.
REGULAR_ONE = ContributorRecord(
    kind=UserKind.HUMAN,
    created_at=NOW - 30 * DAY,
    published_new=10,
    moderated_statements=0,
    last_contradiction_at=None,
    last_refusal_at=None,
)


@pytest.mark.parametrize(
    ("case", "record", "expected"),
    [
        ("every condition met, each at its bound", REGULAR_ONE, ContributorTier.REGULAR),
        (
            "an account a second too young",
            replace(REGULAR_ONE, created_at=NOW - 30 * DAY + SECOND),
            ContributorTier.NEW,
        ),
        (
            "one published statement too few",
            replace(REGULAR_ONE, published_new=9),
            ContributorTier.NEW,
        ),
        (
            "a long history",
            replace(REGULAR_ONE, created_at=NOW - 400 * DAY, published_new=250),
            ContributorTier.REGULAR,
        ),
        (
            "one of its statements hidden or removed by moderation, long ago",
            replace(REGULAR_ONE, created_at=NOW - 400 * DAY, moderated_statements=1),
            ContributorTier.NEW,
        ),
        (
            "a contradiction yesterday",
            replace(REGULAR_ONE, last_contradiction_at=NOW - DAY),
            ContributorTier.NEW,
        ),
        (
            "a contradiction exactly 90 days ago still counts",
            replace(REGULAR_ONE, last_contradiction_at=NOW - 90 * DAY),
            ContributorTier.NEW,
        ),
        (
            "a contradiction more than 90 days ago is forgotten",
            replace(REGULAR_ONE, last_contradiction_at=NOW - 90 * DAY - SECOND),
            ContributorTier.REGULAR,
        ),
        (
            "a refusal 89 days ago",
            replace(REGULAR_ONE, last_refusal_at=NOW - 89 * DAY),
            ContributorTier.NEW,
        ),
        (
            "a refusal more than 90 days ago is forgotten",
            replace(REGULAR_ONE, last_refusal_at=NOW - 91 * DAY),
            ContributorTier.REGULAR,
        ),
        (
            "a brand-new account",
            replace(REGULAR_ONE, created_at=NOW, published_new=0),
            ContributorTier.NEW,
        ),
    ],
)
def test_a_regular_account(case: str, record: ContributorRecord, expected: ContributorTier) -> None:
    assert contributor_tier(record, now=NOW, rule=RULE) is expected, case


def test_the_thresholds_are_the_rules() -> None:
    record = replace(REGULAR_ONE, created_at=NOW - 3 * DAY, published_new=2)
    loose = TierRule(min_age_days=3, min_published=2, clean_days=1)

    assert contributor_tier(record, now=NOW, rule=loose) is ContributorTier.REGULAR
    assert contributor_tier(record, now=NOW, rule=RULE) is ContributorTier.NEW
    recent = replace(record, last_refusal_at=NOW - 2 * DAY)
    assert contributor_tier(recent, now=NOW, rule=loose) is ContributorTier.REGULAR


def test_the_default_rule_is_adr_0034() -> None:
    assert TierRule() == RULE


@pytest.mark.parametrize("kind", [UserKind.BOT, UserKind.ADMIN])
def test_bots_and_administrators_are_not_community_contributors(kind: UserKind) -> None:
    with pytest.raises(InvariantViolationError):
        contributor_tier(replace(REGULAR_ONE, kind=kind), now=NOW, rule=RULE)


@pytest.mark.parametrize(
    "rule",
    [
        {"min_age_days": -1},
        {"min_published": -1},
        {"clean_days": -1},
    ],
)
def test_a_rule_counts_from_zero(rule: dict[str, int]) -> None:
    with pytest.raises(InvariantViolationError):
        TierRule(**rule)


def test_a_record_needs_aware_instants() -> None:
    with pytest.raises(InvariantViolationError):
        replace(REGULAR_ONE, created_at=datetime(2026, 1, 1))  # noqa: DTZ001 (the case tested)
