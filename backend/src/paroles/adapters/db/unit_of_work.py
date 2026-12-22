# SPDX-License-Identifier: AGPL-3.0-or-later
"""One database transaction exposing every repository."""

from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.accounts import (
    SqlLinkAddressLog,
    SqlLinkClientLog,
    SqlLoginLinkRepository,
    SqlRetiredHandleRepository,
    SqlSessionRepository,
    SqlTermsRepository,
)
from paroles.adapters.db.claims import SqlClaimQueryRepository, SqlClaimSummaryRepository
from paroles.adapters.db.moderation import (
    SqlAppealRepository,
    SqlModerationActionRepository,
    SqlReplyRepository,
    SqlReportRepository,
)
from paroles.adapters.db.profile import SqlProfileReader
from paroles.adapters.db.repositories import (
    SqlAdvisoryLocks,
    SqlAuditLog,
    SqlBatchSampleRepository,
    SqlContributionEvidenceRepository,
    SqlContributionRepository,
    SqlPassageRepository,
    SqlPersonRepository,
    SqlPipelineStepRepository,
    SqlPublisherRepository,
    SqlSourceRepository,
    SqlSpeakerAttributionRepository,
    SqlStatementRepository,
    SqlUserRepository,
    SqlVerificationCheckRepository,
)
from paroles.adapters.db.search import SqlLexicalIndex, SqlVectorIndex
from paroles.adapters.db.stance import (
    SqlLlmUsageRepository,
    SqlStanceFeedbackRepository,
    SqlStanceJudgmentRepository,
)
from paroles.adapters.db.topics import SqlTopicRepository
from paroles.ports.accounts import (
    LoginLinkRepository,
    RetiredHandleRepository,
    SessionRepository,
    TermsRepository,
)
from paroles.ports.claims import ClaimQueryRepository
from paroles.ports.moderation import (
    AppealRepository,
    ClientLog,
    ModerationActionRepository,
    ReplyRepository,
    ReportRepository,
)
from paroles.ports.profile import ProfileReader
from paroles.ports.repositories import (
    AdvisoryLocks,
    AuditLog,
    BatchSampleRepository,
    ContributionEvidenceRepository,
    ContributionRepository,
    PassageRepository,
    PersonRepository,
    PipelineStepRepository,
    PublisherRepository,
    SourceRepository,
    SpeakerAttributionRepository,
    StatementRepository,
    UserRepository,
    VerificationCheckRepository,
)
from paroles.ports.search import LexicalIndex, VectorIndex
from paroles.ports.stance import (
    LlmUsageRepository,
    StanceFeedbackRepository,
    StanceJudgmentRepository,
)
from paroles.ports.summary import ClaimSummaryRepository
from paroles.ports.topics import TopicRepository


class SqlUnitOfWork:
    """``async with uow: ...; await uow.commit()``. Leaving without commit rolls back."""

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
    link_clients: ClientLog
    link_addresses: ClientLog
    sessions: SessionRepository
    terms: TermsRepository
    retired_handles: RetiredHandleRepository

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> Self:
        if self._session is not None:
            raise RuntimeError("this unit of work is already open: use one instance per task")
        session = self._session_factory()
        self._session = session
        self.persons = SqlPersonRepository(session)
        self.publishers = SqlPublisherRepository(session)
        self.sources = SqlSourceRepository(session)
        self.statements = SqlStatementRepository(session)
        self.passages = SqlPassageRepository(session)
        self.speaker_attributions = SqlSpeakerAttributionRepository(session)
        self.contributions = SqlContributionRepository(session)
        self.checks = SqlVerificationCheckRepository(session)
        self.steps = SqlPipelineStepRepository(session)
        self.evidence = SqlContributionEvidenceRepository(session)
        self.batch_samples = SqlBatchSampleRepository(session)
        self.locks = SqlAdvisoryLocks(session)
        self.users = SqlUserRepository(session)
        self.audit = SqlAuditLog(session)
        self.lexical_index = SqlLexicalIndex(session)
        self.vector_index = SqlVectorIndex(session)
        self.stance_judgments = SqlStanceJudgmentRepository(session)
        self.stance_feedback = SqlStanceFeedbackRepository(session)
        self.llm_usage = SqlLlmUsageRepository(session)
        self.claim_queries = SqlClaimQueryRepository(session)
        self.claim_summaries = SqlClaimSummaryRepository(session)
        self.topics = SqlTopicRepository(session)
        self.profiles = SqlProfileReader(session)
        self.reports = SqlReportRepository(session)
        self.moderation_actions = SqlModerationActionRepository(session)
        self.appeals = SqlAppealRepository(session)
        self.replies = SqlReplyRepository(session)
        self.login_links = SqlLoginLinkRepository(session)
        self.link_clients = SqlLinkClientLog(session)
        self.link_addresses = SqlLinkAddressLog(session)
        self.sessions = SqlSessionRepository(session)
        self.terms = SqlTermsRepository(session)
        self.retired_handles = SqlRetiredHandleRepository(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        session = self._active()
        self._session = None
        try:
            await session.rollback()  # no-op after commit; discards anything uncommitted
        finally:
            await session.close()

    async def commit(self) -> None:
        await self._active().commit()

    async def rollback(self) -> None:
        await self._active().rollback()

    def _active(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("the unit of work is used outside its 'async with' block")
        return self._session
