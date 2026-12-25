# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistence ports: what the application needs from storage, without saying how.

Writes to versioned entities (person, publisher, source, statement, speaker attribution) always
carry a ``ChangeContext``: the implementation records a revision in the same transaction.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from paroles.domain.claims import PassageCard
from paroles.domain.contribution import ContributionCursor
from paroles.domain.contributor_tier import ContributorRecord
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Passage,
    Person,
    Publisher,
    Source,
    SourceArchive,
    SpeakerAttribution,
    Statement,
    VerificationCheck,
)
from paroles.domain.enums import ContributionStatus, SourceKind
from paroles.domain.errors import ChangeContextError
from paroles.domain.held_entries import HeldEntry
from paroles.domain.ids import (
    ContributionId,
    PassageId,
    PersonId,
    PublisherId,
    SourceId,
    SpeakerAttributionId,
    StatementId,
    UserId,
)
from paroles.domain.import_batch import BatchSample, ContradictedWords
from paroles.domain.revisions import Revision
from paroles.domain.verification_queue import ContributionEvidence, PipelineStep, RetryPolicy
from paroles.ports.accounts import (
    LoginLinkRepository,
    RetiredHandleRepository,
    SessionRepository,
    TermsRepository,
)
from paroles.ports.claims import ClaimQueryRepository
from paroles.ports.moderation import (
    AddressStore,
    AppealRepository,
    ClientLog,
    ModerationActionRepository,
    ReplyRepository,
    ReportRepository,
)
from paroles.ports.profile import ProfileReader
from paroles.ports.search import LexicalIndex, VectorIndex
from paroles.ports.stance import (
    LlmUsageRepository,
    StanceFeedbackRepository,
    StanceJudgmentRepository,
)
from paroles.ports.summary import ClaimSummaryRepository
from paroles.ports.topics import TopicRepository


@dataclass(frozen=True, slots=True)
class ChangeContext:
    """Who changes a versioned entity, and why. Stored with every revision."""

    author_id: UserId
    reason: str
    contribution_id: ContributionId | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.author_id, UUID):
            raise ChangeContextError("a change to a versioned entity needs an author")
        if not self.reason.strip():
            raise ChangeContextError("a change to a versioned entity needs a reason")


class PersonRepository(Protocol):
    async def get(self, person_id: PersonId) -> Person | None: ...
    async def get_by_wikidata_qid(self, qid: str) -> Person | None: ...
    async def by_wikidata_qids(self, qids: Collection[str]) -> Mapping[str, Person]:
        """The persons of these Wikidata IDs, whatever their status, by ID."""
        ...

    async def search(self, query: str, limit: int) -> Sequence[Person]:
        """At most ``limit`` active persons whose display name or a search alias holds ``query``,
        accents and case ignored: first those with a word of the name starting with it, then
        those with a word of an alias, then the others; by name within each group."""
        ...

    async def get_by_an_actor_ref(self, an_actor_ref: str) -> Person | None:
        """The person of this Assembly reference, whatever their status (S25)."""
        ...

    async def by_actor_ref(self) -> Mapping[str, Person]:
        """Active persons with a Wikidata QID, by ``an_actor_ref``: the only persons an adapter
        of Assemblée nationale records may attribute a speech to."""
        ...

    async def written_by(
        self, contribution_ids: Collection[ContributionId]
    ) -> Mapping[ContributionId, PersonId]:
        """The person each of these contributions wrote (a version of theirs points to it),
        for those that wrote one: an accepted proposal, a change by the registry. Each writes
        one person only."""
        ...

    async def add(self, person: Person, context: ChangeContext) -> Person: ...
    async def update(self, person: Person, context: ChangeContext) -> Person:
        """Store the new state; writes a revision only if something changed.

        The last write wins: read the entity inside the same unit of work before changing it.
        """
        ...


class PublisherRepository(Protocol):
    async def get(self, publisher_id: PublisherId) -> Publisher | None: ...
    async def get_by_domain(self, domain: str) -> Publisher | None: ...
    async def add(self, publisher: Publisher, context: ChangeContext) -> Publisher: ...
    async def update(self, publisher: Publisher, context: ChangeContext) -> Publisher: ...


class SourceRepository(Protocol):
    async def get(self, source_id: SourceId) -> Source | None: ...
    async def get_by_external_id(self, kind: SourceKind, external_id: str) -> Source | None: ...
    async def get_by_url(self, canonical_url: str) -> Source | None:
        """A source without external identifier is recognised by its URL (docs/11 §11.5)."""
        ...

    async def shown_at(
        self, urls: Collection[str], externals: Collection[tuple[SourceKind, str]]
    ) -> Sequence[Source]:
        """The sources at one of ``urls`` or of one of ``externals`` (kind, external ID) that a
        public statement of an active person shows (S37: what an upload may be told)."""
        ...

    async def first_at_url(self, canonical_url: str) -> Source | None:
        """The oldest source at this address, whatever its external identifier: a contribution
        names its source by its address only (ADR-0034 point 7)."""
        ...

    async def add(self, source: Source, context: ChangeContext) -> Source: ...
    async def update(self, source: Source, context: ChangeContext) -> Source: ...
    async def archives(self, source_id: SourceId) -> Sequence[SourceArchive]:
        """The copies kept of a source, oldest first."""
        ...

    async def add_archive(self, archive: SourceArchive) -> SourceArchive:
        """Record a copy of a source (a private snapshot, a Wayback Machine capture)."""
        ...


class StatementRepository(Protocol):
    async def get(self, statement_id: StatementId) -> Statement | None:
        """Internal read: returns the statement whatever its visibility."""
        ...

    async def lock(self, statement_id: StatementId) -> Statement | None:
        """Like ``get``, and nobody else may change the statement until the transaction ends."""
        ...

    async def get_public(self, statement_id: StatementId) -> Statement | None:
        """Read for the public: None unless the statement is public and its person active."""
        ...

    async def hold_public(self, statement_id: StatementId) -> Statement | None:
        """Like ``get_public``, and the statement stays as it is until the transaction ends
        (S25c): a decision on it waits, and one that changed it meanwhile is read."""
        ...

    async def revisions(self, statement_id: StatementId) -> Sequence[Revision]:
        """Every stored version of the statement, oldest first, whatever its visibility."""
        ...

    async def list_public_for_person(
        self, person_id: PersonId, *, include_unverifiable: bool = False, limit: int = 50
    ) -> Sequence[Statement]:
        """Public statements of a person, most recent first; none if the person is not active.

        Unverifiable content is left out unless the caller opts in (ADR-0009).
        """
        ...

    async def list_public(self, *, after: StatementId | None, limit: int) -> Sequence[Statement]:
        """Public statements of active persons, in creation order (keyset on the ID)."""
        ...

    async def public_in_sources(self, source_ids: Collection[SourceId]) -> Sequence[Statement]:
        """The public statements of active persons in these sources (S37)."""
        ...

    async def find_in_source(
        self, source_id: SourceId, *, source_record_id: str | None, text_sha256: str
    ) -> Statement | None:
        """The statement of a source with this record ID, else (no record ID) with this text."""
        ...

    async def has_removed_text(self, person_id: PersonId, text_sha256: str) -> bool:
        """Whether these words of the person were removed for a legal reason, in any source."""
        ...

    async def created_by(self, contribution_id: ContributionId) -> Statement | None:
        """The statement a contribution created, whatever its visibility (S35b)."""
        ...

    async def count_public_in_source(self, source_id: SourceId) -> int:
        """How many public statements show this source (S35b)."""
        ...

    async def any_public_in_source(self, source_id: SourceId) -> bool:
        """Whether a public statement shows the source."""
        ...

    async def in_sources_at(
        self, urls: Collection[str], *, external: tuple[SourceKind, str] | None = None
    ) -> Sequence[Statement]:
        """Every statement, whatever its person and visibility, of a source at one of these
        addresses, whatever its external id, or of the source of this kind with this external
        id (a tweet's, whatever its address): the source of a contribution (ADR-0034 point 7).
        In the order of their IDs."""
        ...

    async def moderated_of(self, person_id: PersonId) -> Sequence[Statement]:
        """The statements of the person hidden by moderation or removed for a legal reason, on
        any source, in the order of their IDs."""
        ...

    async def written_by(
        self, contribution_ids: Collection[ContributionId]
    ) -> Mapping[ContributionId, StatementId]:
        """The statement each of these contributions created, for those that created one."""
        ...

    async def of_batch(
        self, batch_id: ContributionId, *, lock: bool = False
    ) -> Sequence[Statement]:
        """The statements the acceptance of a batch wrote (S37), whatever their visibility, by
        id; with ``lock``, each locked until the transaction ends, in ONE batch."""
        ...

    async def last_reasons(
        self, statement_ids: Collection[StatementId]
    ) -> Mapping[StatementId, str]:
        """The reason of the latest revision of each of these statements."""
        ...

    async def add(self, statement: Statement, context: ChangeContext) -> Statement: ...
    async def update(self, statement: Statement, context: ChangeContext) -> Statement:
        """Store the new state and return it with its new ``current_revision``.

        Raises:
            ConflictError: If the statement changed since the given version was read
                (its ``current_revision`` is no longer the stored one).
        """
        ...


class PassageRepository(Protocol):
    """Passages are derived from their statement's text: they are replaced, never revised."""

    async def list_for_statement(self, statement_id: StatementId) -> Sequence[Passage]:
        """Internal read: the passages of a statement in order, whatever their visibility."""
        ...

    async def get_many(self, passage_ids: Sequence[PassageId]) -> Mapping[PassageId, Passage]:
        """The public passages among these IDs (unverifiable ones included); none hidden."""
        ...

    async def cards(
        self, passage_ids: Sequence[PassageId], *, include_unverifiable: bool = False
    ) -> Mapping[PassageId, PassageCard]:
        """The passages among these IDs that a search shows, with their source, publisher,
        contributor and date: searchable ones of active persons, or public ones too when the
        search opted in to unverifiable content (ADR-0009)."""
        ...

    async def replace_for_statement(
        self, statement_id: StatementId, passages: Sequence[Passage]
    ) -> bool:
        """Make ``passages`` the passages of the statement; True if anything was written.

        When the stored passages are cut the same way (same ordinals, texts, positions, time
        spans and rules), they are kept with their IDs and nothing is written.
        """
        ...

    async def context_of(
        self, statement: Statement, *, count: int
    ) -> tuple[Sequence[Passage], Sequence[Passage]]:
        """Up to ``count`` passages just before and just after a statement in its source.

        Taken from the other statements of the source that the default search may show
        (searchable, person active), in the order of the source (``start_ms``), each side in
        reading order. None for a statement without ``start_ms``: its place is unknown.
        """
        ...

    async def adjacent_to(self, statement: Statement) -> tuple[Passage | None, Passage | None]:
        """The passage just before a statement and the one just after, nothing between them.

        Before: the last passage of the statement of the same source that ends where this one
        starts (``end_ms = start_ms``); after: the first passage of the one that starts where it
        ends. None on a side when no statement touches it, when two do, or when that passage is
        not searchable or not of an active person: nothing further away is taken in its place.
        None on both sides for a statement without a time span (ADR-0021).
        """
        ...

    async def statements_to_segment(
        self, segmenter_version: str, *, after: StatementId | None, limit: int
    ) -> Sequence[StatementId]:
        """Statements without passages of this version, whatever their visibility, by ID."""
        ...


class SpeakerAttributionRepository(Protocol):
    async def get(self, attribution_id: SpeakerAttributionId) -> SpeakerAttribution | None: ...
    async def add(
        self, attribution: SpeakerAttribution, context: ChangeContext
    ) -> SpeakerAttribution: ...
    async def update(
        self, attribution: SpeakerAttribution, context: ChangeContext
    ) -> SpeakerAttribution:
        """Store the new state (a validation, a correction); writes a revision only on change."""
        ...


class ContributionRepository(Protocol):
    async def get(self, contribution_id: ContributionId) -> Contribution | None: ...
    async def held_entries(self, contributor_id: UserId) -> Sequence[HeldEntry]:
        """The items of an import bot that wait for a moderator, each with the statement it
        would publish or correct (S35b)."""
        ...

    async def refused_entries(
        self, contributor_id: UserId, source_id: SourceId
    ) -> Sequence[tuple[StatementId, Contribution]]:
        """The items of an import bot that a moderator refused, among the statements of this
        source, each with its statement (S35b)."""
        ...

    async def current_for_statement(
        self, statement_id: StatementId, created_by: ContributionId
    ) -> Contribution | None:
        """The contribution that wrote the statement as it is now.

        Its last published correction, else the contribution that created it.
        """
        ...

    async def list_for_contributor(
        self, contributor_id: UserId, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        """The contributions of an account, newest first, from just after ``after``: never the
        statements a batch published (S37), which its batch stands for."""
        ...

    async def get_for_contributor(
        self, contribution_id: ContributionId, contributor_id: UserId
    ) -> Contribution | None:
        """The contribution if this account made it: another's is not found."""
        ...

    async def all_of_contributor(self, contributor_id: UserId) -> Sequence[Contribution]:
        """Every contribution of an account, oldest first: its export (S24)."""
        ...

    async def lock_waiting(self, contributor_id: UserId) -> Sequence[Contribution]:
        """The contributions of the account that wait for their checks or for a moderator, in
        the order of their IDs, locked until the end of the transaction."""
        ...

    async def recent(
        self, contributor_id: UserId, *, since: datetime
    ) -> tuple[int, datetime | None]:
        """How many proposals the account sent since ``since``, whatever became of them, and
        when the oldest of them was sent: neither its batches, which have their own limit, nor
        the statements their acceptance published (S37)."""
        ...

    async def recent_batches(
        self, contributor_id: UserId, *, since: datetime
    ) -> tuple[int, datetime | None]:
        """As ``recent``, for the batches the account uploaded (S37)."""
        ...

    async def lock_for_contributor(
        self, contribution_id: ContributionId, contributor_id: UserId
    ) -> Contribution | None:
        """As ``get_for_contributor``, as committed now and locked until the end of the
        transaction: two changes of it are made one after the other."""
        ...

    async def next_to_check(
        self, *, now: datetime, policy: RetryPolicy, skip: Collection[ContributionId] = ()
    ) -> Contribution | None:
        """The proposal of a statement, by an account not deleted, that waits for its checks
        and whose step is due at ``now`` (``verification_queue.due_at``): the one due the
        earliest, then the oldest. Nothing is locked; ``skip`` is left out."""
        ...

    async def batches_for_review(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        """A page of the batches that wait for a moderator's decision (S37), oldest first, from
        just after ``after``: those whose sample is checked (or that an appeal of their refusal
        reopened), and the withdrawn ones whose withdrawal is appealed."""
        ...

    async def count_batches_for_review(self) -> int:
        """How many batches ``batches_for_review`` pages through."""
        ...

    async def batch_history(
        self, contributor_id: UserId, *, since: datetime
    ) -> Sequence[tuple[ContributionId, datetime, ContributionStatus]]:
        """The batches of an importer sent from ``since``, newest first: each id, when it was
        sent and its status (never its payload)."""
        ...

    async def batches_to_sample(self) -> Sequence[tuple[ContributionId, UserId]]:
        """The batches of entries, by accounts not deleted, that wait for their sample (S37),
        the oldest first: each id with its importer's. Nothing is locked."""
        ...

    async def record_of(self, contributor: AppUser) -> ContributorRecord:
        """What the tier of an account is decided on, as committed now (ADR-0034 point 5): its
        proposals sent one by one, never its batches nor what they published (S37, ADR-0037)."""
        ...

    async def count_children(
        self, batch_ids: Collection[ContributionId]
    ) -> Mapping[ContributionId, int]:
        """How many statements the acceptance of each batch published (S37); a batch that
        published none is absent."""
        ...

    async def held_for_review(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        """The proposals of statements by persons' accounts (deleted ones too) that the checks
        held for a moderator, oldest first, from just after ``after`` (S25)."""
        ...

    async def proposed_persons(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        """The persons that persons' accounts proposed and that wait for a moderator, oldest
        first, from just after ``after`` (S25)."""
        ...

    async def imports_for_review(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        """The entries of the import bots that wait for a moderator, oldest first, from just
        after ``after`` (S35b)."""
        ...

    async def held_imports(self) -> int:
        """How many entries ``imports_for_review`` lists, in all."""
        ...

    async def count_held(self) -> int:
        """How many proposals of statements ``held_for_review`` lists, in all (S25c)."""
        ...

    async def count_proposed_persons(self) -> int:
        """How many persons ``proposed_persons`` lists, in all (S25c)."""
        ...

    async def add(self, contribution: Contribution) -> Contribution: ...
    async def set_status(self, contribution: Contribution) -> Contribution:
        """Write the status and the decision of ``contribution``: what was sent never changes.

        Raises:
            NotFoundError: If no such contribution exists.
        """
        ...


class VerificationCheckRepository(Protocol):
    async def add(self, check: VerificationCheck) -> VerificationCheck: ...
    async def of_contributions(
        self, contribution_ids: Collection[ContributionId]
    ) -> Sequence[VerificationCheck]:
        """Every check of these contributions, in the order they were made."""
        ...

    async def contradicted_words(
        self, wikidata_qids: Collection[str]
    ) -> Sequence[ContradictedWords]:
        """The words of these persons a check found contradicted by their page (text match or
        speaker identity failed): of a proposal sent alone, and of a sampled line of a batch
        (S37)."""
        ...


class PipelineStepRepository(Protocol):
    async def get(self, entity_type: str, entity_id: UUID, step: str) -> PipelineStep | None:
        """The step of this entity, as committed now. Whoever changes it holds its entity
        first (the contribution, locked)."""
        ...

    async def save(self, step: PipelineStep) -> PipelineStep:
        """Write the step of ``(entity_type, entity_id, step)``, added or replaced."""
        ...

    async def attempts(
        self, entity_type: str, entity_ids: Collection[UUID], step: str
    ) -> Mapping[UUID, int]:
        """How many times the step was tried for each of these entities that has it."""
        ...


class ContributionEvidenceRepository(Protocol):
    async def get(self, contribution_id: ContributionId) -> ContributionEvidence | None: ...
    async def add(self, evidence: ContributionEvidence) -> ContributionEvidence:
        """Record the copy a contribution is held for review on: written once, never
        changed."""
        ...


class BatchSampleRepository(Protocol):
    async def get(self, batch_id: ContributionId) -> BatchSample | None: ...
    async def add(self, sample: BatchSample) -> BatchSample:
        """Record the sample of a batch: drawn once, never changed (S37, ADR-0037).

        Raises:
            ConflictError: If the batch already has one.
        """
        ...


class AdvisoryLocks(Protocol):
    async def hold(self, keys: Sequence[str]) -> None:
        """Hold a lock on each key, in this order, until the end of the transaction: a
        decision on the same keys waits for this one (ADR-0034 point 1)."""
        ...

    async def hold_shared(self, keys: Sequence[str]) -> None:
        """As ``hold``, shared: holders that share a key do not wait for one another, and
        one that ``hold``s it waits for them all, and they for it (S37, ADR-0037)."""
        ...


class UserRepository(AddressStore, Protocol):
    async def get(self, user_id: UserId) -> AppUser | None: ...
    async def get_by_handle(self, handle: str) -> AppUser | None: ...
    async def add(self, user: AppUser) -> AppUser: ...

    async def add_with_address(
        self, user: AppUser, *, email_hash: str, email_encrypted: bytes
    ) -> AppUser:
        """Add a person's account with its address: encrypted, and the keyed hash it is found
        by. The address is never part of the entity (S19, ADR-0032)."""
        ...

    async def set_address(
        self, user_id: UserId, *, email_hash: str, email_encrypted: bytes
    ) -> None:
        """Give an address to an account made without one: a moderator of S15 (S25).

        Raises:
            ConflictError: If another account has this address.
        """
        ...

    async def get_by_email_hash(self, email_hash: str) -> AppUser | None:
        """The account found by this hash of its address, if it was not deleted."""
        ...

    async def address_of(self, user_id: UserId) -> bytes | None:
        """The encrypted address of an account; None for a bot, a moderator without one or a
        deleted account."""
        ...

    async def email_hash_of(self, user_id: UserId) -> str | None:
        """The keyed hash of an account's address; None for a bot, a moderator without one or
        a deleted account."""
        ...

    async def lock(self, user_id: UserId) -> AppUser | None:
        """The account as committed now, locked until the end of the transaction: two
        deletions of it are done one after the other."""
        ...

    async def hold(self, user_id: UserId) -> AppUser | None:
        """The account as committed now, held until the end of the transaction for a change
        of its contributions (S20, ADR-0033): such changes are made one after the other, and
        after a deletion that holds it (``lock``). What only points at the account (a session,
        a contribution) may still be written meanwhile."""
        ...

    async def set_public_profile(self, user_id: UserId, *, public: bool) -> None:
        """Show or hide the account's public profile (S25)."""
        ...

    async def set_roles(self, user_id: UserId, roles: Sequence[str]) -> None:
        """Write the roles of an account (S37: the importer's, from the command line).

        Raises:
            ConflictError: If its kind of account may not have one of them.
        """
        ...

    async def anonymize(self, user: AppUser) -> None:
        """Store a deleted account (``domain.accounts.anonymized``): its new handle, no public
        profile, its time of deletion, and neither its address nor the hash of it."""
        ...


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """One event of the audit, as stored."""

    action: str
    created_at: datetime
    target_type: str | None
    target_id: UUID | None
    details: Mapping[str, object]


class AuditLog(Protocol):
    async def record(
        self,
        action: str,
        *,
        actor_id: UserId | None = None,
        target_type: str | None = None,
        target_id: UUID | None = None,
        details: Mapping[str, object] | None = None,
    ) -> None:
        """Append one event for a sensitive action. Events are never changed or deleted."""
        ...

    async def happened(self, action: str, *, details: Mapping[str, object]) -> bool:
        """Whether an event of this action holds these details (among others)."""
        ...

    async def of_actor(self, actor_id: UserId) -> Sequence[AuditEntry]:
        """The events an account caused, oldest first (the export of an account, S19)."""
        ...


class UnitOfWork(Protocol):
    """One transaction. Nothing is kept unless ``commit`` is called before leaving the block."""

    persons: PersonRepository
    publishers: PublisherRepository
    sources: SourceRepository
    statements: StatementRepository
    passages: PassageRepository
    speaker_attributions: SpeakerAttributionRepository
    contributions: ContributionRepository
    checks: VerificationCheckRepository
    steps: PipelineStepRepository
    evidence: ContributionEvidenceRepository
    batch_samples: BatchSampleRepository
    locks: AdvisoryLocks
    users: UserRepository
    audit: AuditLog
    lexical_index: LexicalIndex
    vector_index: VectorIndex
    stance_judgments: StanceJudgmentRepository
    stance_feedback: StanceFeedbackRepository
    llm_usage: LlmUsageRepository
    claim_queries: ClaimQueryRepository
    claim_summaries: ClaimSummaryRepository
    topics: TopicRepository
    profiles: ProfileReader
    reports: ReportRepository
    moderation_actions: ModerationActionRepository
    appeals: AppealRepository
    replies: ReplyRepository
    login_links: LoginLinkRepository
    # The links asked by a client and for an address, counted by the rate limits.
    link_clients: ClientLog
    link_addresses: ClientLog
    sessions: SessionRepository
    terms: TermsRepository
    retired_handles: RetiredHandleRepository

    async def __aenter__(self) -> Self: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
