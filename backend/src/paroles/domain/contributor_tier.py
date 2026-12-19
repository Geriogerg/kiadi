# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two tiers of a contributor's account (ADR-0009, ADR-0034 point 5). Pure, no I/O.

A new account has no reliable history yet: what its contributions say that could not be checked
waits for a moderator. A regular account's unverifiable contributions are published with that
label.

An account is regular when, at the instant of the decision, every one of these holds (bounds
included, as written):

- it is at least ``min_age_days`` days old (30);
- at least ``min_published`` of its contributions published a new statement (10);
- none of its statements is hidden or removed by moderation, however long ago;
- none of its contributions was contradicted (a failed text, transcript or speaker check) nor
  refused (``auto_rejected`` by its checks, ``rejected`` by a moderator, S25) in the last
  ``clean_days`` days (90): one exactly ``clean_days`` days old still counts.

Only a person's account is a contributor of the community path: an import bot's contributions
are curated, and an administrator's account (a moderator) proposes nothing.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from paroles.domain.enums import UserKind
from paroles.domain.errors import InvariantViolationError


class ContributorTier(StrEnum):
    NEW = "new"
    REGULAR = "regular"


@dataclass(frozen=True, slots=True, kw_only=True)
class TierRule:
    """The thresholds of a regular account (settings ``contributor_regular_*``)."""

    min_age_days: int = 30
    min_published: int = 10
    clean_days: int = 90

    def __post_init__(self) -> None:
        if min(self.min_age_days, self.min_published, self.clean_days) < 0:
            raise InvariantViolationError("the thresholds of a regular account count from zero")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContributorRecord:
    """What the tier of an account is decided on, as the database holds it."""

    kind: UserKind
    created_at: datetime
    published_new: int  # its contributions that published a new statement
    moderated_statements: int  # its statements hidden or removed by moderation, now
    last_contradiction_at: datetime | None  # its last failed text, transcript or speaker check
    last_refusal_at: datetime | None  # its last contribution refused (checks or a moderator)

    def __post_init__(self) -> None:
        for instant in (self.created_at, self.last_contradiction_at, self.last_refusal_at):
            if instant is not None and instant.utcoffset() is None:
                raise InvariantViolationError("the instants of an account's history are aware")


def contributor_tier(
    record: ContributorRecord, *, now: datetime, rule: TierRule
) -> ContributorTier:
    """The tier of the account ``record`` describes, at ``now``.

    Raises:
        InvariantViolationError: For a bot's or an administrator's account, which are not
            contributors of the community path.
    """
    if record.kind is not UserKind.HUMAN:
        raise InvariantViolationError("only a person's account contributes to the community layer")
    clean_since = now - timedelta(days=rule.clean_days)
    setbacks = (record.last_contradiction_at, record.last_refusal_at)
    regular = (
        now - record.created_at >= timedelta(days=rule.min_age_days)
        and record.published_new >= rule.min_published
        and record.moderated_statements == 0
        and all(instant is None or instant < clean_since for instant in setbacks)
    )
    return ContributorTier.REGULAR if regular else ContributorTier.NEW
