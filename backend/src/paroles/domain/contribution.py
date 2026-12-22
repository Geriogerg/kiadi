# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contribution life cycle and publication decision. Pure functions, no I/O.

Every statement enters through a contribution, whether it comes from a bulk-import bot or from
a user. The state machine is the diagram of docs/03-architecture.md §3.6; the publication
decision is the matrix of ADR-0009.
"""

import base64
import binascii
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, Self, overload
from uuid import UUID

from paroles.domain.contributor_tier import ContributorTier
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DataLayer,
    TrustTier,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import InvalidCursorError, InvalidTransition
from paroles.domain.ids import ContributionId

# --- State machine -----------------------------------------------------------------------------


class ContributionEvent(StrEnum):
    START_AUTO_CHECKS = "start_auto_checks"
    WITHDRAW = "withdraw"
    AUTO_REJECT = "auto_reject"
    AUTO_PUBLISH = "auto_publish"
    SEND_TO_REVIEW = "send_to_review"
    APPROVE = "approve"
    REJECT = "reject"
    DISPUTE = "dispute"
    DISMISS_DISPUTE = "dismiss_dispute"
    HIDE = "hide"
    APPEAL = "appeal"  # its contributor contests a moderator's refusal (S25c)
    RESTORE = "restore"  # the moderation lifts its withdrawal of a batch (S37)


_S = ContributionStatus
_E = ContributionEvent

TRANSITIONS: Mapping[tuple[ContributionStatus, ContributionEvent], ContributionStatus] = (
    MappingProxyType(
        {
            (_S.SUBMITTED, _E.START_AUTO_CHECKS): _S.AUTO_CHECKING,
            (_S.SUBMITTED, _E.WITHDRAW): _S.WITHDRAWN,
            (_S.AUTO_CHECKING, _E.AUTO_REJECT): _S.AUTO_REJECTED,
            (_S.AUTO_CHECKING, _E.AUTO_PUBLISH): _S.PUBLISHED,
            (_S.AUTO_CHECKING, _E.SEND_TO_REVIEW): _S.AWAITING_REVIEW,
            (_S.AWAITING_REVIEW, _E.APPROVE): _S.PUBLISHED,
            (_S.AWAITING_REVIEW, _E.REJECT): _S.REJECTED,
            (_S.AWAITING_REVIEW, _E.WITHDRAW): _S.WITHDRAWN,
            (_S.PUBLISHED, _E.DISPUTE): _S.UNDER_DISPUTE,
            (_S.UNDER_DISPUTE, _E.DISMISS_DISPUTE): _S.PUBLISHED,
            (_S.UNDER_DISPUTE, _E.HIDE): _S.HIDDEN_MODERATED,
            # A moderator's refusal may be appealed (S25c, ADR-0036): the contribution waits
            # for a moderator again. An automatic refusal may not: its words are sent again.
            (_S.REJECTED, _E.APPEAL): _S.AWAITING_REVIEW,
        }
    )
)

# A person proposed by a contributor waits for a moderator from the start: nothing checks it on
# its own, a moderator accepts or refuses it (S25, ADR-0036), and an appeal proposes it again
# (S25c). No other kind is decided before its automatic checks; the registry's persons go
# through them (application/registry.py).
PERSON_TRANSITIONS: Mapping[tuple[ContributionStatus, ContributionEvent], ContributionStatus] = (
    MappingProxyType(
        {
            **TRANSITIONS,
            (_S.SUBMITTED, _E.APPROVE): _S.PUBLISHED,
            (_S.SUBMITTED, _E.REJECT): _S.REJECTED,
            (_S.REJECTED, _E.APPEAL): _S.SUBMITTED,
        }
    )
)

# A batch of entries uploaded by an importer (S37, ADR-0037) is never decided by its checks:
# they read a sample of it, then a moderator accepts or refuses it whole. A refusal is appealed
# once; an accepted batch is withdrawn whole by the moderation, and restored when an appeal of
# that withdrawal is upheld for its importer.
BATCH_TRANSITIONS: Mapping[tuple[ContributionStatus, ContributionEvent], ContributionStatus] = (
    MappingProxyType(
        {
            (_S.SUBMITTED, _E.START_AUTO_CHECKS): _S.AUTO_CHECKING,
            (_S.SUBMITTED, _E.WITHDRAW): _S.WITHDRAWN,
            (_S.AUTO_CHECKING, _E.SEND_TO_REVIEW): _S.AWAITING_REVIEW,
            (_S.AWAITING_REVIEW, _E.APPROVE): _S.PUBLISHED,
            (_S.AWAITING_REVIEW, _E.REJECT): _S.REJECTED,
            (_S.AWAITING_REVIEW, _E.WITHDRAW): _S.WITHDRAWN,
            (_S.REJECTED, _E.APPEAL): _S.AWAITING_REVIEW,
            (_S.PUBLISHED, _E.HIDE): _S.HIDDEN_MODERATED,
            (_S.HIDDEN_MODERATED, _E.RESTORE): _S.PUBLISHED,
        }
    )
)

# What no contribution of any kind leaves.
TERMINAL_STATUSES: frozenset[ContributionStatus] = frozenset(ContributionStatus) - {
    status for table in (TRANSITIONS, PERSON_TRANSITIONS, BATCH_TRANSITIONS) for status, _ in table
}

_ARROWS_OF: Mapping[
    ContributionKind, Mapping[tuple[ContributionStatus, ContributionEvent], ContributionStatus]
] = MappingProxyType(
    {
        ContributionKind.ADD_PERSON: PERSON_TRANSITIONS,
        ContributionKind.IMPORT_BATCH: BATCH_TRANSITIONS,
    }
)


def _arrows(
    kind: ContributionKind | None,
) -> Mapping[tuple[ContributionStatus, ContributionEvent], ContributionStatus]:
    return TRANSITIONS if kind is None else _ARROWS_OF.get(kind, TRANSITIONS)


def transition(
    status: ContributionStatus,
    event: ContributionEvent,
    *,
    kind: ContributionKind | None = None,
) -> ContributionStatus:
    """Return the status reached by applying ``event`` to ``status``, for a contribution of
    ``kind`` (None: the arrows every kind has).

    Raises:
        InvalidTransition: If the diagram has no such arrow.
    """
    try:
        return _arrows(kind)[(status, event)]
    except KeyError:
        raise InvalidTransition(status, event) from None


def allowed_events(
    status: ContributionStatus, *, kind: ContributionKind | None = None
) -> frozenset[ContributionEvent]:
    """Return the events that ``status`` accepts, for a contribution of ``kind``."""
    return frozenset(event for (source, event) in _arrows(kind) if source is status)


# --- Publication decision (ADR-0009) -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """The part of a verification check that the publication decision needs."""

    kind: CheckKind
    result: CheckResult


@dataclass(frozen=True, slots=True)
class PublicationDecision:
    """Outcome of the automatic checks for one contribution."""

    status: ContributionStatus
    verification_level: VerificationLevel
    visibility: Visibility

    @property
    def event(self) -> ContributionEvent:
        """The state machine event that moves ``auto_checking`` to ``status``."""
        return _EVENT_FOR_STATUS[self.status]


_EVENT_FOR_STATUS: Mapping[ContributionStatus, ContributionEvent] = MappingProxyType(
    {
        _S.AUTO_REJECTED: _E.AUTO_REJECT,
        _S.AWAITING_REVIEW: _E.SEND_TO_REVIEW,
        _S.PUBLISHED: _E.AUTO_PUBLISH,
    }
)

_REFUSED = PublicationDecision(
    _S.AUTO_REJECTED, VerificationLevel.REJECTED, Visibility.HIDDEN_PENDING
)
_HELD_FOR_REVIEW = PublicationDecision(
    _S.AWAITING_REVIEW, VerificationLevel.PENDING, Visibility.HIDDEN_PENDING
)


def _published(level: VerificationLevel) -> PublicationDecision:
    return PublicationDecision(_S.PUBLISHED, level, Visibility.PUBLIC)


# A failure of one of these refuses the contribution: no usable source URL or an uploaded file
# (schema), a private individual, or content that is already there.
_REFUSAL_CHECKS = frozenset({CheckKind.SCHEMA_VALID, CheckKind.PUBLIC_FIGURE, CheckKind.DUPLICATE})
# A failure of one of these contradicts the contribution: the source is readable and says
# something else, or the speaker is someone else.
_CONTRADICTION_CHECKS = frozenset(
    {CheckKind.TEXT_MATCH, CheckKind.ASR_MATCH, CheckKind.SPEAKER_IDENTITY}
)
_QUOTE_MATCH_CHECKS = frozenset({CheckKind.TEXT_MATCH, CheckKind.ASR_MATCH})


@overload
def decide_publication(
    layer: Literal[DataLayer.CURATED], trust_tier: TrustTier, checks: Iterable[CheckOutcome]
) -> PublicationDecision: ...


@overload
def decide_publication(
    layer: DataLayer,
    trust_tier: TrustTier,
    checks: Iterable[CheckOutcome],
    *,
    contributor_tier: ContributorTier,
) -> PublicationDecision: ...


def decide_publication(
    layer: DataLayer,
    trust_tier: TrustTier,
    checks: Iterable[CheckOutcome],
    *,
    contributor_tier: ContributorTier | None = None,
) -> PublicationDecision:
    """Apply the ADR-0009 publication matrix to the results of the automatic checks.

    Rules, first match wins:

    1. A refusal check failed -> refused.
    2. A contradiction check failed -> not published, review queue.
    3. A check asks for review, or the schema check did not pass -> review queue (fail closed).
    4. Curated layer: official source with every check passed -> published as ``official``;
       anything else -> review queue.
    5. Community layer:
       - quote found, archive created, known publisher -> published as ``auto_verified``;
       - quote found otherwise -> published as ``quote_found_unrated_source``;
       - quote could not be checked -> published as ``unverifiable`` for a regular account,
         review queue for a new one (ADR-0034 point 5). Such content keeps
         ``visibility=public`` and is excluded from default search by its verification level.

    A contradicted contribution is never published, whatever the layer, the publisher or the
    contributor's tier. A community decision needs the contributor's tier (the type says so, and
    a call without it raises ``TypeError``); the curated layer (bot imports) has none.
    """
    if layer is DataLayer.COMMUNITY and contributor_tier is None:
        raise TypeError("a community decision needs the contributor's tier")
    outcomes = tuple(checks)
    failed = {outcome.kind for outcome in outcomes if outcome.result is CheckResult.FAIL}
    passed = {outcome.kind for outcome in outcomes if outcome.result is CheckResult.PASS} - failed

    if failed & _REFUSAL_CHECKS:
        return _REFUSED
    needs_review = any(outcome.result is CheckResult.NEEDS_REVIEW for outcome in outcomes)
    if failed & _CONTRADICTION_CHECKS or needs_review or CheckKind.SCHEMA_VALID not in passed:
        return _HELD_FOR_REVIEW
    if layer is DataLayer.CURATED:
        all_passed = all(outcome.result is CheckResult.PASS for outcome in outcomes)
        return _decide_curated(trust_tier, all_passed=all_passed)
    return _decide_community(trust_tier, passed, contributor_tier or ContributorTier.NEW)


def _decide_curated(trust_tier: TrustTier, *, all_passed: bool) -> PublicationDecision:
    if trust_tier is TrustTier.OFFICIAL and all_passed:
        return _published(VerificationLevel.OFFICIAL)
    return _HELD_FOR_REVIEW


def _decide_community(
    trust_tier: TrustTier, passed: set[CheckKind], contributor_tier: ContributorTier
) -> PublicationDecision:
    if not passed & _QUOTE_MATCH_CHECKS:
        if contributor_tier is ContributorTier.NEW:
            return _HELD_FOR_REVIEW  # no reliable history yet (ADR-0009)
        return _published(VerificationLevel.UNVERIFIABLE)
    known_publisher = trust_tier is not TrustTier.UNVERIFIED
    if known_publisher and CheckKind.ARCHIVE_CREATED in passed:
        return _published(VerificationLevel.AUTO_VERIFIED)
    return _published(VerificationLevel.QUOTE_FOUND_UNRATED_SOURCE)


# --- A page of an account's contributions (S20) --------------------------------------------------

_CURSOR_MAX_CHARS = 200
_NOT_A_CURSOR = "the cursor is not one of this server"


@dataclass(frozen=True, slots=True)
class ContributionCursor:
    """Where a page of contributions ended, newest first: the next one starts just after this
    contribution."""

    created_at: datetime
    contribution_id: ContributionId

    def encode(self) -> str:
        """An opaque token, safe in a URL."""
        payload = {"t": self.created_at.isoformat(), "i": str(self.contribution_id)}
        raw = json.dumps(payload, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, value: str) -> Self:
        """The cursor that ``encode`` wrote.

        Raises:
            InvalidCursorError: For anything else. The message never holds the value.
        """
        if not value or len(value) > _CURSOR_MAX_CHARS:
            raise InvalidCursorError(_NOT_A_CURSOR)
        try:
            raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
            payload = json.loads(raw)
            created_at = datetime.fromisoformat(payload["t"])
            contribution_id = ContributionId(UUID(payload["i"]))
        except (binascii.Error, ValueError, KeyError, TypeError, AttributeError):
            raise InvalidCursorError(_NOT_A_CURSOR) from None
        if created_at.tzinfo is None:
            raise InvalidCursorError(_NOT_A_CURSOR)
        return cls(created_at, contribution_id)
