# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker that checks the contributions S20 leaves waiting (roadmap S21, ADR-0034 points 1,
3, 4, 5, 8, 9 and 17).

One contribution at a time, in three moves:

1. **The claim**, a short transaction in the order of the lock rule (ADR-0033): the account
   held, its deletion re-read, the contribution locked and still ``submitted``, its step due.
   The step counts one attempt more and runs. At the last attempt the contribution goes to
   review there, without reading anything again (``could_not_be_checked``).
2. **The outside work**, under one time limit and in no transaction: the page fetched (never
   an audio or a video, never a page of X) or the tweet read through oEmbed, the body received
   set aside (``ports.snapshots``), then ``verify_entry``. A source that could not be read this
   time, a time limit, any exception: a failed attempt, which keeps a fixed code only, and the
   step is due again after a pause.
3. **The decision**, a second transaction in the same order. A contribution withdrawn or whose
   account was deleted meanwhile, or a step another worker took since (its lease ended), and
   the work is thrown away. Then advisory locks on the source and on the words, the checks that
   read the database, the publication decision with the contributor's tier, the checks stored
   (written once), the two moves of the contribution (audited), and what the decision writes:
   the statement through the ``EntryWriter`` with a reference to the kept copy (the page, or the
   answer of oEmbed), or the evidence of a contribution held for review. The copy set aside is
   removed once committed or thrown away.

Logs, ``pipeline_step.last_error`` and the audit carry fixed codes and ids only: never what an
exception said, an address, a text of the page, a handle (point 17).
"""

import asyncio
import contextlib
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pydantic import ValidationError

from paroles.application.contributions import audit_transition
from paroles.application.entry_writer import EntryWriter
from paroles.application.seed import REGISTRY_BOT_HANDLE
from paroles.application.verify_entry import (
    EntryChecks,
    Finding,
    TryLater,
    TweetRead,
    XAccounts,
    needs_page,
    needs_tweet,
    verify_entry,
)
from paroles.domain.contribution import (
    ContributionEvent,
    PublicationDecision,
    decide_publication,
)
from paroles.domain.contributor_tier import ContributorTier, TierRule, contributor_tier
from paroles.domain.duplicates import find_duplicates
from paroles.domain.entities import AppUser, Contribution, Person, SourceArchive, Statement
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    CheckKind,
    CheckResult,
    ContributionStatus,
    DataLayer,
    PersonStatus,
    PipelineStepStatus,
    TrustTier,
)
from paroles.domain.errors import ConfigurationError, ConflictError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.verification_queue import (
    CONTENT_TYPE_MAX,
    CONTRIBUTION_ENTITY,
    VERIFY_STEP,
    ContributionEvidence,
    PipelineStep,
    RetryPolicy,
    claimed,
    decision_locks,
    done,
    due_at,
    failed,
)
from paroles.ports.fetch import FetchedPage, PageFetcher
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import ChangeContext, UnitOfWork
from paroles.ports.snapshots import SnapshotStore, StagedCopy
from paroles.ports.tweets import Tweet, TweetReader, TweetUnavailable


class WorkOutcome(StrEnum):
    """What became of one contribution taken by the worker."""

    PUBLISHED = "published"
    AWAITING_REVIEW = "awaiting_review"
    AUTO_REJECTED = "auto_rejected"
    RETRY = "retry"  # a failed attempt: due again after a pause
    DISCARDED = "discarded"  # withdrawn, its account deleted, or taken by another worker


@dataclass(frozen=True, slots=True)
class Checked:
    contribution_id: ContributionId
    outcome: WorkOutcome | str


class WorkLog(Protocol):
    """Where the worker says what it did: an event and fixed fields (ids, codes, counts)."""

    def __call__(self, event: str, /, **fields: str | int) -> None: ...


def _silent(event: str, /, **fields: str | int) -> None:
    """A log that says nothing."""


async def duplicate_finding(
    uow: UnitOfWork, entry: EntryV1, person: Person, *, urls: Collection[str]
) -> Finding:
    """The duplicate check of ``entry`` (ADR-0034 point 7), made under the decision's locks:
    the statements of its source (at one of ``urls``, the address sent and the one the page
    ended at, or by its kind and external id: a tweet's, whatever its address) and those of
    ``person`` that moderation hid or removed. Its internal reasons and the statements it rests
    on stay in its details."""
    ref = entry.source
    external = None if ref.external_id is None else (ref.kind, ref.external_id)
    verdict = find_duplicates(
        entry.text,
        person_id=person.id,
        on_the_source=await uow.statements.in_sources_at(urls, external=external),
        moderated=await uow.statements.moderated_of(person.id),
    )
    extra: dict[str, tuple[str, ...]] = {}
    if verdict.reasons:
        extra["reasons"] = tuple(reason.value for reason in verdict.reasons)
    if verdict.statements:
        extra["statements"] = tuple(str(statement) for statement in verdict.statements)
    return Finding(CheckKind.DUPLICATE, verdict.result, verdict.code, extra)


# Why the checks decided as they did; the decision's own words, never shown with a page's text.
_REASONS = {
    ContributionStatus.PUBLISHED: "published by its checks",
    ContributionStatus.AWAITING_REVIEW: "held for review by its checks",
    ContributionStatus.AUTO_REJECTED: "refused by its checks",
}
_KEPT = frozenset({ContributionStatus.PUBLISHED, ContributionStatus.AWAITING_REVIEW})
PUBLISHER_REASON = "publisher of a checked page, from the registry"
# The last attempt reads nothing: a moderator looks (ADR-0034 point 1).
NOT_CHECKED = Finding(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, "could_not_be_checked")


async def publish_contributed(
    uow: UnitOfWork,
    writer: EntryWriter,
    checked: EntryV1,
    *,
    person: Person,
    contribution: Contribution,
    decision: PublicationDecision,
    engine_version: str,
    reason: str | None = None,
) -> Statement:
    """Write the statement of a published contribution: its publisher first (from the registry,
    in the name of its bot), then the statement in the name of its contributor."""
    registry = await uow.users.get_by_handle(REGISTRY_BOT_HANDLE)
    if registry is None:
        raise ConfigurationError("the bot accounts are missing: run `paroles admin seed`")
    publisher_id, _ = await writer.publisher(
        uow, checked, ChangeContext(author_id=registry.id, reason=PUBLISHER_REASON)
    )
    return await writer.create_contributed(
        uow,
        checked,
        person=person,
        contribution=contribution,
        decision=decision,
        publisher_id=publisher_id,
        engine_version=engine_version,
        reason=reason,
    )


async def archive_copy(
    uow: UnitOfWork,
    statement: Statement,
    *,
    storage_key: str,
    sha256: str,
    captured_at: datetime,
) -> None:
    """The kept copy, referenced by the statement's source once per content while that copy
    lives: an archive the purge marked expired refers to a file it removed, so a copy kept
    again gets a live archive of its own."""
    for archive in await uow.sources.archives(statement.source_id):
        if (
            archive.provider is ArchiveProvider.INTERNAL_SNAPSHOT
            and archive.status is ArchiveStatus.OK
            and archive.sha256 == sha256
        ):
            return
    await uow.sources.add_archive(
        SourceArchive(
            id=uuid7(),
            source_id=statement.source_id,
            provider=ArchiveProvider.INTERNAL_SNAPSHOT,
            status=ArchiveStatus.OK,
            storage_key=storage_key,
            sha256=sha256,
            captured_at=captured_at,
        )
    )


def x_accounts_of(person: Person) -> XAccounts:
    return XAccounts(checked=person.x_accounts, wikidata=person.x_accounts_wikidata)


def person_finding(person: Person | None) -> Finding:
    """A contribution names a person of the site, active now: else it is refused."""
    if person is None or person.status is not PersonStatus.ACTIVE:
        return Finding(CheckKind.PUBLIC_FIGURE, CheckResult.FAIL, "person_not_active")
    return Finding(CheckKind.PUBLIC_FIGURE, CheckResult.PASS, "active_person")


def failure_code(error: Exception) -> str:
    """The fixed code a failed attempt keeps, never what ``error`` says."""
    if isinstance(error, TimeoutError):
        return "work_timeout"
    if isinstance(error, ValidationError):
        return "invalid_entry"
    if isinstance(error, ConflictError):
        return "conflict"
    if isinstance(error, OSError):
        return "storage_error"
    return "unexpected_error"


def declared_type(page: FetchedPage) -> str:
    """The content type a copy of ``page`` keeps: its header as received when there is one a
    copy can keep (it names the charset), else its media type."""
    header = (page.content_type_header or "").strip()
    return header if 0 < len(header) <= CONTENT_TYPE_MAX else page.content_type


# The content type of a kept answer of oEmbed: JSON, in UTF-8 (ADR-0034 point 8).
OEMBED_CONTENT_TYPE = "application/json"


@dataclass(frozen=True, slots=True)
class _Claim:
    contribution: Contribution
    step: PipelineStep


@dataclass(frozen=True, slots=True)
class _Copy:
    """A copy set aside, as a decision keeps it: where its source ended, when it was received,
    and its content type as received."""

    staged: StagedCopy
    final_url: str
    captured_at: datetime
    content_type: str


@dataclass(slots=True)
class _Work:
    """What the outside work found; the copy it set aside, removed whatever happens next."""

    entry: EntryV1 | None = None
    page: FetchedPage | None = None
    tweet: Tweet | None = None
    accounts: XAccounts | None = None  # the person's accounts the checks of a tweet read
    oembed_at: datetime | None = None  # when the answer of oEmbed set aside was received
    staged: StagedCopy | None = None
    result: EntryChecks | TryLater | None = None

    def copy(self, checked: EntryV1) -> _Copy | None:
        """The copy set aside, if any: of the page, or of the answer of oEmbed (a tweet's, or one
        without its embed), whose address is the one the checks of the tweet keep."""
        if self.staged is None:
            return None
        if self.page is not None:
            page = self.page
            return _Copy(self.staged, page.final_url, page.fetched_at, declared_type(page))
        if self.oembed_at is not None:
            return _Copy(self.staged, checked.source.url, self.oembed_at, OEMBED_CONTENT_TYPE)
        return None


class VerifyContributions:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        fetcher: PageFetcher,
        tweets: TweetReader,
        reader: PageReader,
        snapshots: SnapshotStore,
        publishers: RegisteredPublishers,
        writer: EntryWriter,
        policy: RetryPolicy,
        tier_rule: TierRule,
        work_timeout_s: float,
        engine_version: str,
        clock: Callable[[], datetime],
        log: WorkLog = _silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._fetcher = fetcher
        self._tweets = tweets
        self._reader = reader
        self._snapshots = snapshots
        self._publishers = publishers
        self._writer = writer
        self._policy = policy
        self._tier_rule = tier_rule
        self._work_timeout_s = work_timeout_s
        # The verifier and the reader of pages: an outcome can change with either.
        self._version = f"{engine_version}+{reader.version}"
        self._clock = clock
        self._log = log

    async def run_once(self) -> list[Checked]:
        """Check every contribution due now, each once; what became of them, in order."""
        handled: list[Checked] = []
        seen: set[ContributionId] = set()
        while (checked := await self.check_next(skip=seen)) is not None:
            handled.append(checked)
            seen.add(checked.contribution_id)
        return handled

    async def run(self, *, stop: asyncio.Event, idle_s: float) -> None:
        """Check contributions until ``stop`` is set, which ends the loop once the current one
        is done; wait ``idle_s`` when none is due, or after an error of the database."""
        while not stop.is_set():
            try:
                checked = await self.check_next()
            except Exception as error:
                self._log("worker_error", error=type(error).__name__)
                checked = None
            if checked is None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), idle_s)

    async def check_next(self, *, skip: Collection[ContributionId] = ()) -> Checked | None:
        """Check the contribution due first; None when none is due."""
        claim = await self._claim(skip)
        if claim is None or isinstance(claim, Checked):
            return claim
        work = _Work()
        try:
            async with asyncio.timeout(self._work_timeout_s):
                await self._outside(claim, work)
            if isinstance(work.result, EntryChecks) and work.entry is not None:
                return await self._decide(claim, work.entry, work.result, work)
            code = work.result.code if isinstance(work.result, TryLater) else "unexpected_error"
            return await self._failed(claim, code)
        except Exception as error:
            return await self._failed(claim, failure_code(error), error=type(error).__name__)
        finally:
            if work.staged is not None:
                with contextlib.suppress(OSError):  # left over: the purge removes it
                    self._snapshots.discard(work.staged)

    # --- 1. The claim -----------------------------------------------------------------------------

    async def _claim(self, skip: Collection[ContributionId]) -> _Claim | Checked | None:
        now = self._clock()
        async with self._uow_factory() as uow:
            found = await uow.contributions.next_to_check(now=now, policy=self._policy, skip=skip)
            if found is None:
                return None
            held = await self._held(uow, found)
            if held is None:
                return Checked(found.id, WorkOutcome.DISCARDED)
            _, contribution = held
            step = await uow.steps.get(CONTRIBUTION_ENTITY, contribution.id, VERIFY_STEP)
            due = due_at(step, created_at=contribution.created_at, policy=self._policy)
            if due is None or due > now:  # taken meanwhile by another worker
                return Checked(found.id, WorkOutcome.DISCARDED)
            step = await uow.steps.save(claimed(step, entity_id=contribution.id, now=now))
            if step.attempts < self._policy.max_attempts:
                await uow.commit()
                return _Claim(contribution, step)
            # A tier changes nothing when a check asks for review.
            decision = decide_publication(
                DataLayer.COMMUNITY,
                TrustTier.UNVERIFIED,
                [NOT_CHECKED.outcome],
                contributor_tier=ContributorTier.NEW,
            )
            await self._record(uow, contribution, (NOT_CHECKED,), decision, now=now)
            await uow.steps.save(done(step, now=now))
            await uow.commit()
        return self._decided(contribution.id, decision, step)

    @staticmethod
    async def _held(uow: UnitOfWork, found: Contribution) -> tuple[AppUser, Contribution] | None:
        """The account held, then the contribution locked, if both still wait (the lock rule,
        ADR-0033); None otherwise."""
        account = await uow.users.hold(found.contributor_id)
        if account is None or account.deleted_at is not None:
            return None
        locked = await uow.contributions.lock_for_contributor(found.id, found.contributor_id)
        if locked is None or locked.status is not ContributionStatus.SUBMITTED:
            return None
        return account, locked

    async def _still_ours(
        self, uow: UnitOfWork, claim: _Claim
    ) -> tuple[AppUser, Contribution, PipelineStep] | None:
        """As ``_held``, and the step still the one this worker took."""
        held = await self._held(uow, claim.contribution)
        if held is None:
            return None
        step = await uow.steps.get(CONTRIBUTION_ENTITY, claim.contribution.id, VERIFY_STEP)
        if (
            step is None
            or step.status is not PipelineStepStatus.RUNNING
            or step.attempts != claim.step.attempts
        ):
            return None
        return *held, step

    # --- 2. The outside work ----------------------------------------------------------------------

    async def _outside(self, claim: _Claim, work: _Work) -> None:
        entry = EntryV1.model_validate(claim.contribution.payload)
        work.entry = entry
        names, accounts = await self._known(entry)
        work.accounts = accounts
        staging = f"{claim.contribution.id}-{claim.step.attempts}"
        fetched: FetchedPage | TweetRead | None = None
        if needs_tweet(entry):
            fetched = await self._tweets.read(entry.source.url)
            if isinstance(fetched, Tweet):
                work.tweet = fetched
            received = fetched if isinstance(fetched, Tweet | TweetUnavailable) else None
            if received is not None and received.answer is not None and received.read_at:
                work.oembed_at = received.read_at
                work.staged = self._snapshots.stage(received.answer, name=staging)
        elif needs_page(entry):
            fetched = await self._fetcher.fetch(entry.source.url)
            if isinstance(fetched, FetchedPage):
                work.page = fetched
                work.staged = self._snapshots.stage(fetched.body, name=staging)
        # Reading a page takes its time (a child process in production): not in the loop.
        work.result = await asyncio.to_thread(
            verify_entry,
            entry,
            fetched,
            staged=work.staged,
            reader=self._reader,
            publishers=self._publishers,
            names=names,
            accounts=accounts,
        )

    async def _known(self, entry: EntryV1) -> tuple[tuple[str, ...], XAccounts]:
        """The person's attribution names and accounts on X, as the checks read them."""
        async with self._uow_factory() as uow:
            person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
        if person is None:
            return (), XAccounts()
        return person.attribution_names(), x_accounts_of(person)

    def _rechecked(
        self, proposed: EntryV1, checks: EntryChecks, work: _Work, person: Person | None
    ) -> EntryChecks:
        """The checks of a tweet again when the person's accounts changed during the outside
        work (``registry sync``): an account taken out of persons.yaml stops publishing alone,
        one checked meanwhile publishes (ADR-0034 point 15). The tweet's words are read again,
        in this process: a few lines of HTML."""
        if work.tweet is None or person is None or x_accounts_of(person) == work.accounts:
            return checks
        again = verify_entry(
            proposed,
            work.tweet,
            staged=work.staged,
            reader=self._reader,
            publishers=self._publishers,
            names=person.attribution_names(),
            accounts=x_accounts_of(person),
        )
        if not isinstance(again, EntryChecks):  # what oEmbed answered always gives checks
            raise TypeError("the checks of a tweet read gave no findings")
        return again

    async def _failed(self, claim: _Claim, code: str, **logged: str) -> Checked:
        now = self._clock()
        async with self._uow_factory() as uow:
            mine = await self._still_ours(uow, claim)
            if mine is None:
                return self._discarded(claim)
            *_, step = mine
            step = await uow.steps.save(failed(step, code, now=now))
            await uow.commit()
        self._log(
            "contribution_check_failed",
            contribution=str(claim.contribution.id),
            attempt=step.attempts,
            code=code,
            **logged,
        )
        return Checked(claim.contribution.id, WorkOutcome.RETRY)

    def _discarded(self, claim: _Claim) -> Checked:
        self._log("contribution_check_discarded", contribution=str(claim.contribution.id))
        return Checked(claim.contribution.id, WorkOutcome.DISCARDED)

    # --- 3. The decision --------------------------------------------------------------------------

    async def _decide(
        self, claim: _Claim, proposed: EntryV1, checks: EntryChecks, work: _Work
    ) -> Checked:
        now = self._clock()
        checked = checks.entry
        async with self._uow_factory() as uow:
            mine = await self._still_ours(uow, claim)
            if mine is None:
                return self._discarded(claim)
            account, contribution, step = mine
            ref = checked.source
            urls = (proposed.source.url, ref.url)
            await uow.locks.hold(
                decision_locks(
                    urls=urls,
                    external=None if ref.external_id is None else (ref.kind, ref.external_id),
                    person_qid=checked.person.wikidata_qid,
                    text=checked.text,
                    publisher_domain=ref.publisher_domain,
                )
            )
            # What the locks guard is read from here on: what a decision before held them for
            # is committed and seen.
            person = await uow.persons.get_by_wikidata_qid(checked.person.wikidata_qid)
            # A tweet's id is its lock (held above): its address may lose its author here.
            checks = self._rechecked(proposed, checks, work, person)
            checked = checks.entry
            urls = (proposed.source.url, checked.source.url)
            findings = (*checks.findings, person_finding(person))
            if person is not None:
                findings = (*findings, await duplicate_finding(uow, checked, person, urls=urls))
            tier = contributor_tier(
                await uow.contributions.record_of(account), now=now, rule=self._tier_rule
            )
            decision = decide_publication(
                DataLayer.COMMUNITY,
                checks.trust_tier,
                [finding.outcome for finding in findings],
                contributor_tier=tier,
            )
            final = await self._record(uow, contribution, findings, decision, now=now)
            copy = work.copy(checked)
            kept = (
                self._snapshots.keep(copy.staged)
                if copy is not None and decision.status in _KEPT
                else None
            )
            if decision.status is ContributionStatus.PUBLISHED and person is not None:
                statement = await self._publish(uow, checked, person, final, decision)
                if kept is not None and copy is not None:
                    await self._archive(uow, statement, kept, copy)
            elif kept is not None and copy is not None:
                await uow.evidence.add(
                    ContributionEvidence(
                        contribution_id=contribution.id,
                        storage_key=kept,
                        sha256=copy.staged.sha256,
                        final_url=copy.final_url,
                        captured_at=copy.captured_at,
                        content_type=copy.content_type,
                    )
                )
            await uow.steps.save(done(step, now=now))
            await uow.commit()
        return self._decided(contribution.id, decision, step)

    async def _record(
        self,
        uow: UnitOfWork,
        contribution: Contribution,
        findings: Sequence[Finding],
        decision: PublicationDecision,
        *,
        now: datetime,
    ) -> Contribution:
        """Store the checks, then move the contribution through ``auto_checking`` to the
        decided status, each move in the audit."""
        for finding in findings:
            await uow.checks.add(
                finding.check(contribution.id, engine_version=self._version, created_at=now)
            )
        checking = contribution.apply(ContributionEvent.START_AUTO_CHECKS)
        await uow.contributions.set_status(checking)
        await audit_transition(uow, contribution, checking, by=None)
        final = replace(
            checking.apply(decision.event),
            decided_at=now,
            decision_reason=_REASONS[decision.status],
        )
        await uow.contributions.set_status(final)
        await audit_transition(uow, checking, final, by=None)
        return final

    async def _publish(
        self,
        uow: UnitOfWork,
        checked: EntryV1,
        person: Person,
        contribution: Contribution,
        decision: PublicationDecision,
    ) -> Statement:
        return await publish_contributed(
            uow,
            self._writer,
            checked,
            person=person,
            contribution=contribution,
            decision=decision,
            engine_version=self._version,
        )

    @staticmethod
    async def _archive(uow: UnitOfWork, statement: Statement, kept: str, copy: _Copy) -> None:
        await archive_copy(
            uow,
            statement,
            storage_key=kept,
            sha256=copy.staged.sha256,
            captured_at=copy.captured_at,
        )

    def _decided(
        self, contribution_id: ContributionId, decision: PublicationDecision, step: PipelineStep
    ) -> Checked:
        outcome = WorkOutcome(decision.status.value)
        self._log(
            "contribution_checked",
            contribution=str(contribution_id),
            attempt=step.attempts,
            outcome=outcome.value,
        )
        return Checked(contribution_id, outcome)
