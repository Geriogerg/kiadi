# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sample of a batch of entries (roadmap S37, ADR-0037).

At its first claim of a batch the worker draws the lines it checks (``sample_lines``, a seed of
its own, kept in ``batch_sample``: never shown to whoever sent the batch). Then it checks one
sampled line per claim, each with its own step ``sample:<line>`` and its own retries, under the
lease and the time limit of a contribution (ADR-0034 point 1): it reads the line's page and
records what the checks found on the batch, each check naming its line. A line past its
attempts is recorded as not checked. Once every sampled line has its checks, the batch goes
through ``auto_checking`` to ``awaiting_review``: a moderator decides it. The batch stays
``submitted`` until then, so its importer may still withdraw it.

The worker never writes a statement and keeps no copy of a page: the acceptance of a batch
publishes the file's words, never a page's (ADR-0037)."""

import asyncio
import secrets
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from paroles.application.contributions import audit_transition
from paroles.application.verify_contributions import NOT_CHECKED, failure_code
from paroles.application.verify_entry import EntryChecks, Finding, TryLater, verify_entry
from paroles.application.worker_loop import WorkLog, silent
from paroles.domain.contribution import ContributionEvent
from paroles.domain.entities import Contribution
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import CheckKind, ContributionStatus, PipelineStepStatus
from paroles.domain.ids import ContributionId, UserId
from paroles.domain.import_batch import BatchPayload, BatchSample, sample_lines, sample_step
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.verification_queue import (
    CONTRIBUTION_ENTITY,
    PipelineStep,
    RetryPolicy,
    claimed,
    done,
    due_at,
    failed,
)
from paroles.ports.fetch import PageFetcher
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import UnitOfWork

# Why the batch waits for a moderator: the decision's own words, never shown with a page's text.
SENT_TO_REVIEW_REASON = "sent to review with its sample checked"


class SampleOutcome(StrEnum):
    """What became of one claim of a batch."""

    CHECKED = "checked"  # a sampled line read, its checks recorded
    RETRY = "retry"  # a failed attempt on a line: due again after a pause
    NOT_CHECKED = "not_checked"  # a line past its attempts: a moderator looks
    SENT_TO_REVIEW = "sent_to_review"  # every sampled line has its checks
    DISCARDED = "discarded"  # withdrawn, its account deleted, or taken by another worker


@dataclass(frozen=True, slots=True)
class Sampled:
    batch_id: ContributionId
    outcome: SampleOutcome
    line: int | None = None  # the sampled line, when the claim took one


@dataclass(frozen=True, slots=True)
class _Claim:
    batch_id: ContributionId
    importer_id: UserId
    line: int
    entry: EntryV1
    step: PipelineStep


def _new_seed() -> str:
    return secrets.token_hex(16)


def line_findings(findings: Collection[Finding], line: int) -> tuple[Finding, ...]:
    """What a batch records of the checks of one of its lines: each names the line; none says
    whether a copy was kept, for a batch keeps none (ADR-0037)."""
    return tuple(
        replace(finding, extra={**finding.extra, "line": str(line)})
        for finding in findings
        if finding.kind is not CheckKind.ARCHIVE_CREATED
    )


class SampleBatches:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        fetcher: PageFetcher,
        reader: PageReader,
        publishers: RegisteredPublishers,
        policy: RetryPolicy,
        sample_size: int,
        work_timeout_s: float,
        engine_version: str,
        clock: Callable[[], datetime],
        log: WorkLog = silent,
        seed: Callable[[], str] = _new_seed,
    ) -> None:
        self._uow_factory = uow_factory
        self._fetcher = fetcher
        self._reader = reader
        self._publishers = publishers
        self._policy = policy
        self._sample_size = sample_size
        self._work_timeout_s = work_timeout_s
        # The verifier and the reader of pages, as the checks of a contribution are signed.
        self._version = f"{engine_version}+{reader.version}"
        self._clock = clock
        self._log = log
        self._seed = seed

    async def run_once(self) -> list[Sampled]:
        """Take every sampled line due now, each once, then send the batches whose sample is
        checked to review; what became of each claim, in order."""
        handled: list[Sampled] = []
        seen: set[tuple[ContributionId, int | None]] = set()
        while (sampled := await self.sample_next(skip=seen)) is not None:
            handled.append(sampled)
            seen.add((sampled.batch_id, sampled.line))
        return handled

    async def sample_next(
        self, *, skip: Collection[tuple[ContributionId, int | None]] = ()
    ) -> Sampled | None:
        """Take the first line due of the oldest batch that has one, or send to review a batch
        whose sample is checked; None when there is nothing to do. ``skip`` leaves out lines
        (``(batch, line)``) and batches (``(batch, None)``)."""
        async with self._uow_factory() as uow:
            waiting = await uow.contributions.batches_to_sample()
        for batch_id, importer_id in waiting:
            if (batch_id, None) in skip:
                continue
            claim = await self._claim(batch_id, importer_id, skip)
            if claim is None:
                continue
            if isinstance(claim, Sampled):
                return claim
            return await self._check(claim)
        return None

    # --- 1. The claim -----------------------------------------------------------------------------

    async def _claim(
        self,
        batch_id: ContributionId,
        importer_id: UserId,
        skip: Collection[tuple[ContributionId, int | None]],
    ) -> _Claim | Sampled | None:
        now = self._clock()
        async with self._uow_factory() as uow:
            batch = await self._held(uow, batch_id, importer_id)
            if batch is None:
                return Sampled(batch_id, SampleOutcome.DISCARDED)
            payload = BatchPayload.read(batch.payload)
            sample = await uow.batch_samples.get(batch.id)
            if sample is None:
                sample = await uow.batch_samples.add(self._drawn(batch.id, payload, now))
            waiting = False
            for line in sample.lines:
                name = sample_step(line)
                step = await uow.steps.get(CONTRIBUTION_ENTITY, batch.id, name)
                due = due_at(step, created_at=sample.drawn_at, policy=self._policy)
                if due is None:  # done
                    continue
                waiting = True
                if due > now or (batch.id, line) in skip:
                    continue
                step = await uow.steps.save(
                    claimed(step, entity_id=batch.id, now=now, step_name=name)
                )
                if step.attempts < self._policy.max_attempts:
                    await uow.commit()
                    entry = {each.line: each.entry for each in payload.lines}[line]
                    return _Claim(batch.id, importer_id, line, entry, step)
                # The last attempt reads nothing: a moderator looks (ADR-0034 point 1).
                await self._record(uow, batch.id, line, (NOT_CHECKED,), now=now)
                await uow.steps.save(done(step, now=now))
                await uow.commit()
                self._log("batch_line_not_checked", batch=str(batch.id), line=line)
                return Sampled(batch.id, SampleOutcome.NOT_CHECKED, line)
            if waiting:
                await uow.commit()  # the sample, when it was drawn now
                return None
            await self._send_to_review(uow, batch, now=now)
            await uow.commit()
        self._log("batch_sent_to_review", batch=str(batch_id))
        return Sampled(batch_id, SampleOutcome.SENT_TO_REVIEW)

    def _drawn(self, batch_id: ContributionId, payload: BatchPayload, now: datetime) -> BatchSample:
        seed = self._seed()
        lines = sample_lines(seed, (each.line for each in payload.lines), self._sample_size)
        return BatchSample(batch_id=batch_id, seed=seed, lines=lines, drawn_at=now)

    @staticmethod
    async def _held(
        uow: UnitOfWork, batch_id: ContributionId, importer_id: UserId
    ) -> Contribution | None:
        """The account held, then the batch locked, if both still wait (the lock rule,
        ADR-0033); None otherwise."""
        account = await uow.users.hold(importer_id)
        if account is None or account.deleted_at is not None:
            return None
        locked = await uow.contributions.lock_for_contributor(batch_id, importer_id)
        if locked is None or locked.status is not ContributionStatus.SUBMITTED:
            return None
        return locked

    async def _still_ours(self, uow: UnitOfWork, claim: _Claim) -> PipelineStep | None:
        """The step of the line, if the batch still waits and the step is the one this worker
        took; None otherwise."""
        if await self._held(uow, claim.batch_id, claim.importer_id) is None:
            return None
        step = await uow.steps.get(CONTRIBUTION_ENTITY, claim.batch_id, claim.step.step)
        if (
            step is None
            or step.status is not PipelineStepStatus.RUNNING
            or step.attempts != claim.step.attempts
        ):
            return None
        return step

    # --- 2. The outside work ----------------------------------------------------------------------

    async def _check(self, claim: _Claim) -> Sampled:
        try:
            async with asyncio.timeout(self._work_timeout_s):
                result = await self._outside(claim)
            if isinstance(result, EntryChecks):
                return await self._checked(claim, result)
            return await self._failed(claim, result.code)
        except Exception as error:
            return await self._failed(claim, failure_code(error), error=type(error).__name__)

    async def _outside(self, claim: _Claim) -> EntryChecks | TryLater:
        async with self._uow_factory() as uow:
            person = await uow.persons.get_by_wikidata_qid(claim.entry.person.wikidata_qid)
        names = () if person is None else person.attribution_names()
        fetched = await self._fetcher.fetch(claim.entry.source.url)
        # Reading a page takes its time (a child process in production): not in the loop.
        return await asyncio.to_thread(
            verify_entry,
            claim.entry,
            fetched,
            staged=None,
            reader=self._reader,
            publishers=self._publishers,
            names=names,
        )

    # --- 3. What the claim found ------------------------------------------------------------------

    async def _checked(self, claim: _Claim, checks: EntryChecks) -> Sampled:
        now = self._clock()
        async with self._uow_factory() as uow:
            step = await self._still_ours(uow, claim)
            if step is None:
                return self._discarded(claim)
            await self._record(uow, claim.batch_id, claim.line, checks.findings, now=now)
            await uow.steps.save(done(step, now=now))
            await uow.commit()
        self._log(
            "batch_line_checked",
            batch=str(claim.batch_id),
            line=claim.line,
            attempt=claim.step.attempts,
        )
        return Sampled(claim.batch_id, SampleOutcome.CHECKED, claim.line)

    async def _failed(self, claim: _Claim, code: str, **logged: str) -> Sampled:
        now = self._clock()
        async with self._uow_factory() as uow:
            step = await self._still_ours(uow, claim)
            if step is None:
                return self._discarded(claim)
            step = await uow.steps.save(failed(step, code, now=now))
            await uow.commit()
        self._log(
            "batch_line_check_failed",
            batch=str(claim.batch_id),
            line=claim.line,
            attempt=step.attempts,
            code=code,
            **logged,
        )
        return Sampled(claim.batch_id, SampleOutcome.RETRY, claim.line)

    def _discarded(self, claim: _Claim) -> Sampled:
        self._log("batch_line_check_discarded", batch=str(claim.batch_id), line=claim.line)
        return Sampled(claim.batch_id, SampleOutcome.DISCARDED, claim.line)

    async def _record(
        self,
        uow: UnitOfWork,
        batch_id: ContributionId,
        line: int,
        findings: Collection[Finding],
        *,
        now: datetime,
    ) -> None:
        for finding in line_findings(findings, line):
            await uow.checks.add(
                finding.check(batch_id, engine_version=self._version, created_at=now)
            )

    @staticmethod
    async def _send_to_review(uow: UnitOfWork, batch: Contribution, *, now: datetime) -> None:
        """Move the batch through ``auto_checking`` to ``awaiting_review``, each move in the
        audit."""
        checking = batch.apply(ContributionEvent.START_AUTO_CHECKS)
        await uow.contributions.set_status(checking)
        await audit_transition(uow, batch, checking, by=None)
        waiting = replace(
            checking.apply(ContributionEvent.SEND_TO_REVIEW),
            decided_at=now,
            decision_reason=SENT_TO_REVIEW_REASON,
        )
        await uow.contributions.set_status(waiting)
        await audit_transition(uow, checking, waiting, by=None)
