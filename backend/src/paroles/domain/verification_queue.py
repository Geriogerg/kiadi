# SPDX-License-Identifier: AGPL-3.0-or-later
"""The queue of the contributions that wait for their checks (roadmap S21, ADR-0034 point 1).
Pure, no I/O.

A contribution waits in ``submitted``. A worker takes it in a short transaction and writes its
step ``verify`` (``pipeline_step``): one attempt more, ``running``, the instant. A step taken is
due again once its lease ends (the worker was killed: that attempt counts); a step that failed,
after a pause that grows with its attempts (1 min, 10 min, 1 h, then 6 h); a step done, never.
At its last attempt a contribution goes to review without being read again. A failure keeps a
fixed code, never what an exception said (point 17).

The decision takes its locks in one order, whoever decides: the account, the contribution (the
lock rule of ADR-0033), then advisory locks on the addresses of the source, sorted, then on the
person with the words of the quote. Two decisions that could write the same source, or the
same words of the same person, are made one after the other.
"""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from paroles.domain.enums import PipelineStepStatus, SourceKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.quote_match import bare_words

CONTRIBUTION_ENTITY = "contribution"
VERIFY_STEP = "verify"
# What ``pipeline_step.last_error`` may hold (the CHECK of migration 0035): a word of the code.
ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
# The longest Content-Type a copy keeps (the CHECK of migration 0036); a longer one is no media
# type and a charset, and is not kept.
CONTENT_TYPE_MAX = 255


@dataclass(frozen=True, slots=True, kw_only=True)
class RetryPolicy:
    """When a step is taken again (settings ``worker_*``): a lease, the pauses after a
    failure (the last one repeats), and the attempt that sends the contribution to review."""

    lease_s: int = 15 * 60
    backoff_s: tuple[int, ...] = (60, 10 * 60, 60 * 60, 6 * 60 * 60)
    max_attempts: int = 5

    def __post_init__(self) -> None:
        if self.lease_s < 1 or self.max_attempts < 1:
            raise InvariantViolationError("a lease and the attempts count from one")
        if not self.backoff_s or min(self.backoff_s) < 1:
            raise InvariantViolationError("a failed step pauses at least a second")

    @property
    def lease(self) -> timedelta:
        return timedelta(seconds=self.lease_s)

    def pause_after(self, attempts: int) -> timedelta:
        """The pause after the failure of attempt number ``attempts`` (from 1)."""
        return timedelta(seconds=self.backoff_s[min(max(attempts, 1), len(self.backoff_s)) - 1])


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineStep:
    """One step of a pipeline for one entity (``pipeline_step``)."""

    id: UUID
    entity_type: str
    entity_id: UUID
    step: str
    status: PipelineStepStatus
    attempts: int
    updated_at: datetime
    last_error: str | None = None

    def __post_init__(self) -> None:
        if self.attempts < 0:
            raise InvariantViolationError("attempts count from zero")
        if self.updated_at.utcoffset() is None:
            raise InvariantViolationError("updated_at must be timezone-aware")
        if self.last_error is not None and not ERROR_CODE.fullmatch(self.last_error):
            raise InvariantViolationError("a step keeps a fixed code, never a message")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContributionEvidence:
    """The copy of the page a contribution is held for review on (ADR-0034 point 8): where it
    is kept, the SHA-256 of what it holds, the address the page was read at and when, and its
    ``content_type`` as received (the Content-Type header of a page, which names its charset;
    ``application/json`` for the answer of oEmbed): a copy is decoded again as it was read.
    None for a copy kept before it was recorded (migration 0036)."""

    contribution_id: ContributionId
    storage_key: str
    sha256: str
    final_url: str
    captured_at: datetime
    content_type: str | None = None

    def __post_init__(self) -> None:
        if not _SHA256.fullmatch(self.sha256):
            raise InvariantViolationError("a copy is named by its SHA-256, in lower-case hex")
        if not self.storage_key.strip():
            raise InvariantViolationError("a copy has a storage key")
        if self.content_type is not None and not 0 < len(self.content_type) <= CONTENT_TYPE_MAX:
            raise InvariantViolationError(
                f"a content type holds 1 to {CONTENT_TYPE_MAX} characters"
            )
        if self.captured_at.utcoffset() is None:
            raise InvariantViolationError("captured_at must be timezone-aware")


def due_at(
    step: PipelineStep | None, *, created_at: datetime, policy: RetryPolicy
) -> datetime | None:
    """When the checks of a contribution made at ``created_at`` may be taken; None: never."""
    if step is None:
        return created_at
    if step.status is PipelineStepStatus.RUNNING:
        return step.updated_at + policy.lease
    if step.status is PipelineStepStatus.FAILED:
        return step.updated_at + policy.pause_after(step.attempts)
    return None


def claimed(
    step: PipelineStep | None, *, entity_id: UUID, now: datetime, step_name: str = VERIFY_STEP
) -> PipelineStep:
    """The step once a worker takes it: one attempt more, running since ``now``; a step taken
    for the first time is named ``step_name``."""
    if step is None:
        return PipelineStep(
            id=uuid7(),
            entity_type=CONTRIBUTION_ENTITY,
            entity_id=entity_id,
            step=step_name,
            status=PipelineStepStatus.RUNNING,
            attempts=1,
            updated_at=now,
        )
    return replace(
        step, status=PipelineStepStatus.RUNNING, attempts=step.attempts + 1, updated_at=now
    )


def failed(step: PipelineStep, code: str, *, now: datetime) -> PipelineStep:
    """The step after a failed attempt, which keeps ``code``.

    Raises:
        InvariantViolationError: If ``code`` is not a fixed code (a word of ``[a-z0-9_]``).
    """
    return replace(step, status=PipelineStepStatus.FAILED, last_error=code, updated_at=now)


def done(step: PipelineStep, *, now: datetime) -> PipelineStep:
    return replace(step, status=PipelineStepStatus.DONE, last_error=None, updated_at=now)


def quote_fingerprint(text: str) -> str:
    """The SHA-256 of the words of a quote, without their typography, case or accents."""
    return hashlib.sha256(" ".join(bare_words(text)).encode("utf-8")).hexdigest()


# The key every decision that publishes takes SHARED before its own keys, and that the
# acceptance of a batch takes alone (S37, ADR-0037): one key instead of one per line of a batch.
DECISIONS_GATE = "decisions-gate"


def decision_locks(
    *,
    urls: Iterable[str],
    external: tuple[SourceKind, str] | None,
    person_qid: str,
    text: str,
    publisher_domain: str | None = None,
) -> tuple[str, ...]:
    """The keys of the advisory locks of a decision, in the order they are taken: the
    publisher of the page (``publisher_domain``, which the decision may create), then the
    source (its external id, its addresses), sorted and each once, then the person and the
    words. Every decision takes them in this order: none waits for a key another holds while
    holding one that other waits for."""
    publisher = () if publisher_domain is None else (f"publisher:{publisher_domain}",)
    sources = {f"source-url:{url}" for url in urls}
    if external is not None:
        kind, external_id = external
        sources.add(f"source-id:{kind.value}:{external_id}")
    return (*publisher, *sorted(sources), f"quote:{person_qid}:{quote_fingerprint(text)}")
