# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI dependencies: the only place where the API wires concrete adapters."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from http import HTTPStatus
from importlib.metadata import version
from typing import Protocol

import httpx
import structlog
from fastapi import HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncEngine

from paroles.adapters.crypto import settings_cipher
from paroles.adapters.db.health import database_is_up
from paroles.adapters.db.locks import PgStreamLocks
from paroles.adapters.db.session import create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.kept_copies import SnapshotCopies
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.sources.registry_files import PUBLISHERS_FILE, load_publishers
from paroles.adapters.sources.wikidata import WikidataPersonDirectory
from paroles.adapters.web.extraction import page_reader
from paroles.application.accounts import Accounts
from paroles.application.appeal_desk import AppealDesk
from paroles.application.classify_stance import ClassifyStance
from paroles.application.contributions import Contributions
from paroles.application.contributor_profile import GetContributorProfile
from paroles.application.decide_persons import DecidePersons
from paroles.application.entry_writer import EntryWriter
from paroles.application.feedback_desk import FeedbackDesk
from paroles.application.find_persons import FindPersons
from paroles.application.import_batches import ImportBatches
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.moderation_desk import ModerationDesk
from paroles.application.notify_decisions import DecisionNotifier
from paroles.application.passage_context import PassageContexts
from paroles.application.person_profile import GetPersonProfile
from paroles.application.reject_report import RejectReport
from paroles.application.report_desk import ReportDesk
from paroles.application.request_reply import RequestReply
from paroles.application.review_batches import ReviewBatches
from paroles.application.review_contributions import ReviewContributions
from paroles.application.review_imports import ReviewImports
from paroles.application.search_claim import SearchClaim
from paroles.application.search_passages import SearchPassages
from paroles.application.send_report import SendReport
from paroles.application.send_stance_feedback import SendStanceFeedback
from paroles.application.statement_history import GetStatementHistory
from paroles.application.statement_page import GetStatementPage, StatementPage
from paroles.application.write_summary import WriteSummary
from paroles.domain.claims import MethodVersion, client_fingerprint
from paroles.domain.errors import RegistryError
from paroles.domain.ids import StatementId
from paroles.domain.publishers import RegisteredPublishers
from paroles.ports.auth import AuthService
from paroles.ports.mail import Mailer
from paroles.ports.person_directory import PersonDirectory
from paroles.ports.repositories import UnitOfWork
from paroles.ports.reranker import Reranker
from paroles.ports.search import Embedder
from paroles.ports.stance import StanceClassifier
from paroles.ports.summary import SummaryWriter
from paroles.settings import Settings

DatabaseCheck = Callable[[], Awaitable[bool]]


def get_engine(request: Request) -> AsyncEngine:
    """Return the engine created by the application factory."""
    engine: AsyncEngine = request.app.state.engine
    return engine


def get_database_check(request: Request) -> DatabaseCheck:
    """Return a zero-argument coroutine function telling whether the database answers."""
    return partial(database_is_up, get_engine(request))


def no_index(response: Response) -> None:
    """Search results and person cards are never indexed (pages are ``noindex``)."""
    response.headers["X-Robots-Tag"] = "noindex"


def no_store(response: Response) -> None:
    """An answer about an account is kept by no cache (S19)."""
    response.headers["Cache-Control"] = "no-store"


def get_find_persons(request: Request) -> FindPersons:
    """Find persons and read their cards, on the application role's engine."""
    session_factory = create_session_factory(get_engine(request))
    return FindPersons(lambda: SqlUnitOfWork(session_factory))


def get_person_profile(request: Request) -> GetPersonProfile:
    """The profile of a person (card, themes, timeline), on the application role's engine."""
    session_factory = create_session_factory(get_engine(request))
    return GetPersonProfile(lambda: SqlUnitOfWork(session_factory))


def get_contributor_profile(request: Request) -> GetContributorProfile:
    """The public profile of a contributor (S24), on the application role's engine."""
    session_factory = create_session_factory(get_engine(request))
    return GetContributorProfile(lambda: SqlUnitOfWork(session_factory))


class StatementPageQuery(Protocol):
    async def run(self, statement_id: StatementId) -> StatementPage | None: ...


def get_statement_page(request: Request) -> StatementPageQuery:
    """The read model of a statement's page, on the application role's engine."""
    session_factory = create_session_factory(get_engine(request))
    return GetStatementPage(lambda: SqlUnitOfWork(session_factory))


def get_statement_history(request: Request) -> GetStatementHistory:
    """The public history of a statement, on the application role's engine."""
    session_factory = create_session_factory(get_engine(request))
    return GetStatementHistory(lambda: SqlUnitOfWork(session_factory))


def get_send_feedback(request: Request) -> SendStanceFeedback:
    """Feedback on a stance label, on the application role's engine: it needs no model."""
    session_factory = create_session_factory(get_engine(request))
    settings: Settings = request.app.state.settings
    return SendStanceFeedback(
        lambda: SqlUnitOfWork(session_factory), per_label_limit=settings.feedback_per_label_limit
    )


@dataclass(frozen=True, slots=True)
class ClaimModels:
    """The models a claim search runs, loaded by the composition root (``paroles.asgi``).

    Without a classifier, passages are streamed unclassified; without a writer, no summary. A
    classifier that is not ``paid`` runs on this machine (the NLI model): no budget, no ledger.
    """

    embedder: Embedder
    reranker: Reranker | None = None
    classifier: StanceClassifier | None = None
    writer: SummaryWriter | None = None
    paid_classifier: bool = True


def build_search_claim(engine: AsyncEngine, settings: Settings, models: ClaimModels) -> SearchClaim:
    """The claim search of the settings, on the application role's engine."""
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    budget = settings.llm_monthly_budget_eur
    classify = None
    if models.classifier is not None:
        classify = ClassifyStance(
            uow_factory,
            models.classifier,
            monthly_budget_eur=budget if models.paid_classifier else None,
            concurrency=settings.stance_concurrency,
        )
    summarize = None
    if models.writer is not None:
        summarize = WriteSummary(
            uow_factory,
            models.writer,
            monthly_budget_eur=budget,
            slots=None if classify is None else classify.slots,
        )
    return SearchClaim(
        uow_factory,
        SearchPassages(uow_factory, models.embedder, reranker=models.reranker),
        classify,
        summarize,
        PassageContexts(uow_factory),
        passages=settings.claim_passages,
        batch_size=settings.claim_batch_size,
        min_confidence=settings.stance_min_confidence,
        conclusion_minimum=settings.conclusion_min_passages,
        rate_limit=settings.claim_rate_limit,
        rate_window_s=settings.claim_rate_window_s,
        min_statement_words=settings.claim_min_statement_words,
        locks=PgStreamLocks(engine),
    )


@dataclass(frozen=True, slots=True)
class Intake:
    """What the forms of the site record: notices and requests for a right of reply."""

    send_report: SendReport
    request_reply: RequestReply


def build_intake(engine: AsyncEngine, settings: Settings, mailer: Mailer) -> Intake | None:
    """The intake of the forms, on the application role's engine; None without the key that
    encrypts the address of their senders (``PAROLES_PII_KEY``)."""
    cipher = settings_cipher(settings)
    if cipher is None:
        return None
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    site_url = settings.public_site_url
    # One limit for both forms, each counted apart.
    rate_limit, rate_window_s = settings.report_rate_limit, settings.report_rate_window_s
    return Intake(
        send_report=SendReport(
            uow_factory,
            cipher,
            mailer,
            site_url=site_url,
            rate_limit=rate_limit,
            rate_window_s=rate_window_s,
        ),
        request_reply=RequestReply(
            uow_factory,
            cipher,
            mailer,
            site_url=site_url,
            rate_limit=rate_limit,
            rate_window_s=rate_window_s,
            max_chars=settings.reply_max_chars,
        ),
    )


def _intake(request: Request, what: str) -> Intake:
    """The intake of the app.

    Raises:
        HTTPException: 503 if the app was started without its key.
    """
    intake: Intake | None = request.app.state.intake
    if intake is None:
        raise HTTPException(
            HTTPStatus.SERVICE_UNAVAILABLE, detail=f"{what} are not available on this server."
        )
    return intake


def get_send_report(request: Request) -> SendReport:
    """The intake of notices of the app; 503 if the app was started without its key."""
    return _intake(request, "Reports").send_report


def get_request_reply(request: Request) -> RequestReply:
    """The intake of requests for a right of reply; 503 if the app was started without its
    key."""
    return _intake(request, "Replies").request_reply


def build_accounts(engine: AsyncEngine, settings: Settings, mailer: Mailer) -> Accounts | None:
    """The accounts, on the application role's engine; None without the key that encrypts
    their addresses (``PAROLES_PII_KEY``) or the one they are found by
    (``PAROLES_AUTH_SECRET``)."""
    cipher = settings_cipher(settings)
    if cipher is None or settings.auth_secret is None:
        return None
    session_factory = create_session_factory(engine)
    return Accounts(
        lambda: SqlUnitOfWork(session_factory),
        cipher,
        mailer,
        lookup_key=settings.auth_secret.get_secret_value(),
        site_url=settings.public_site_url,
        link_ttl_s=settings.login_link_ttl_s,
        session_ttl_s=settings.session_ttl_s,
        client_limit=settings.link_client_limit,
        client_window_s=settings.link_client_window_s,
        address_hourly_limit=settings.link_address_hourly_limit,
        address_daily_limit=settings.link_address_daily_limit,
    )


def get_accounts(request: Request) -> AuthService:
    """The accounts of the app.

    Raises:
        HTTPException: 503 if the app was started without their keys.
    """
    accounts: AuthService | None = request.app.state.accounts
    if accounts is None:
        raise HTTPException(
            HTTPStatus.SERVICE_UNAVAILABLE, detail="Accounts are not available on this server."
        )
    return accounts


def build_contributions(engine: AsyncEngine, settings: Settings) -> Contributions:
    """The contributions of the accounts, on the application role's engine. They need no key
    of their own: a route of a session answers 503 without the keys of the accounts."""
    session_factory = create_session_factory(engine)
    return Contributions(
        lambda: SqlUnitOfWork(session_factory),
        max_quote_chars=settings.contribution_max_quote_chars,
        limit=settings.contribution_limit,
        limit_regular=settings.contribution_limit_regular,
        window_s=settings.contribution_window_s,
        tier_rule=settings.tier_rule,
    )


def get_contributions(request: Request) -> Contributions:
    """The contributions of the app."""
    contributions: Contributions = request.app.state.contributions
    return contributions


def _log(event: str, /, **fields: str | int) -> None:
    structlog.get_logger("paroles.moderation").info(event, **fields)


def build_review(
    engine: AsyncEngine, settings: Settings, mailer: Mailer
) -> ReviewContributions | None:
    """The moderation of held contributions (S25): it reads the worker's copies and the
    registry of publishers, and tells the contributors by mail. None without the key of the
    addresses, or while the registry cannot be read."""
    cipher = settings_cipher(settings)
    if cipher is None:
        return None
    try:
        publishers = load_publishers(settings.registry_dir / PUBLISHERS_FILE)
    except RegistryError:
        return None
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    def now() -> datetime:
        return datetime.now(UTC)

    return ReviewContributions(
        uow_factory,
        copies=SnapshotCopies(FileSnapshotStore(settings.snapshot_dir)),
        reader=page_reader(settings),
        publishers=RegisteredPublishers(publishers),
        writer=EntryWriter(publishers={publisher.domain: publisher for publisher in publishers}),
        engine_version=version("paroles"),
        clock=now,
        notifier=DecisionNotifier(
            uow_factory, cipher, mailer, site_url=settings.public_site_url, clock=now, log=_log
        ),
        log=_log,
    )


# Wikidata as the moderation reads it from the API (S25): one item at a time, while a moderator
# waits; no cache on disk (the API has no folder of its own); two attempts, ten seconds each.
_WIKIDATA_TIMEOUT_S = 10.0
_WIKIDATA_ATTEMPTS = 2


def build_directory(settings: Settings) -> tuple[PersonDirectory, httpx.AsyncClient]:
    """Wikidata, read by the moderation of proposed persons, and the client the app closes."""
    client = httpx.AsyncClient(timeout=httpx.Timeout(_WIKIDATA_TIMEOUT_S))
    directory = WikidataPersonDirectory(
        client,
        user_agent=f"paroles/{version('paroles')} (+{settings.contact_url})",
        endpoint=settings.wikidata_endpoint,
        cache_dir=None,
        max_attempts=_WIKIDATA_ATTEMPTS,
    )
    return directory, client


def build_decide_persons(
    engine: AsyncEngine, settings: Settings, mailer: Mailer, directory: PersonDirectory
) -> DecidePersons | None:
    """The moderation of proposed persons (S25): it reads Wikidata and tells the contributors
    by mail. None without the key of the addresses."""
    cipher = settings_cipher(settings)
    if cipher is None:
        return None
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    def now() -> datetime:
        return datetime.now(UTC)

    return DecidePersons(
        uow_factory,
        directory=directory,
        clock=now,
        notifier=DecisionNotifier(
            uow_factory, cipher, mailer, site_url=settings.public_site_url, clock=now, log=_log
        ),
        log=_log,
    )


async def get_decide_persons(request: Request) -> DecidePersons:
    """The moderation of proposed persons of the app, made at its first use, with the app's
    Wikidata (given to the app, or made then and closed with it). A coroutine, without any
    await: it runs on the event loop, so two first requests never make two Wikidata clients
    (a plain function would run in a thread of its own).

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    state = request.app.state
    decide: DecidePersons | None = state.decide_persons
    if decide is None:
        directory: PersonDirectory | None = state.directory
        if directory is None:
            directory, state.directory_client = build_directory(state.settings)
            state.directory = directory
        decide = build_decide_persons(state.engine, state.settings, state.mailer, directory)
        if decide is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.decide_persons = decide
    return decide


def build_appeal_desk(engine: AsyncEngine, settings: Settings, mailer: Mailer) -> AppealDesk | None:
    """The desk of appeals of hidden statements (S25c): it answers them with a decision on the
    statement, and tells the contributor and the notifiers by mail. It needs no registry. None
    without the key of the addresses."""
    cipher = settings_cipher(settings)
    if cipher is None:
        return None
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    def now() -> datetime:
        return datetime.now(UTC)

    notifier = DecisionNotifier(
        uow_factory, cipher, mailer, site_url=settings.public_site_url, clock=now, log=_log
    )
    moderate = ModerateStatement(uow_factory, cipher=cipher, notifier=notifier, clock=now, log=_log)
    return AppealDesk(uow_factory, moderate, clock=now)


def get_appeal_desk(request: Request) -> AppealDesk:
    """The desk of appeals of the app, made at its first use.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    state = request.app.state
    desk: AppealDesk | None = state.appeal_desk
    if desk is None:
        desk = build_appeal_desk(state.engine, state.settings, state.mailer)
        if desk is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.appeal_desk = desk
    return desk


def build_report_desk(engine: AsyncEngine, settings: Settings, mailer: Mailer) -> ReportDesk | None:
    """The desk of reports (S25c): a moderator reads each notice and its sender, then decides
    it; the notifier and the contributor are told by mail. It needs no registry. None without
    the key of the addresses."""
    cipher = settings_cipher(settings)
    if cipher is None:
        return None
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    def now() -> datetime:
        return datetime.now(UTC)

    notifier = DecisionNotifier(
        uow_factory, cipher, mailer, site_url=settings.public_site_url, clock=now, log=_log
    )
    moderate = ModerateStatement(uow_factory, cipher=cipher, notifier=notifier, clock=now, log=_log)
    reject = RejectReport(uow_factory, cipher=cipher, notifier=notifier, clock=now, log=_log)
    return ReportDesk(uow_factory, cipher, moderate, reject)


def get_report_desk(request: Request) -> ReportDesk:
    """The desk of reports of the app, made at its first use.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    state = request.app.state
    desk: ReportDesk | None = state.report_desk
    if desk is None:
        desk = build_report_desk(state.engine, state.settings, state.mailer)
        if desk is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.report_desk = desk
    return desk


def build_feedback_desk(engine: AsyncEngine, settings: Settings) -> FeedbackDesk | None:
    """The desk of readers' feedback (S25c): a moderator reviews each once. It needs no
    registry. None without the key of the addresses, as every desk of moderation: a moderator
    signs in with an address."""
    if settings_cipher(settings) is None:
        return None
    session_factory = create_session_factory(engine)
    return FeedbackDesk(lambda: SqlUnitOfWork(session_factory))


def get_feedback_desk(request: Request) -> FeedbackDesk:
    """The desk of feedback of the app, made at its first use.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    state = request.app.state
    desk: FeedbackDesk | None = state.feedback_desk
    if desk is None:
        desk = build_feedback_desk(state.engine, state.settings)
        if desk is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.feedback_desk = desk
    return desk


def build_moderation_desk(engine: AsyncEngine, settings: Settings) -> ModerationDesk | None:
    """The front page of the desk (S25c): what waits in each section. It needs no registry
    nor Wikidata. None without the key of the addresses, as every desk of moderation."""
    if settings_cipher(settings) is None:
        return None
    session_factory = create_session_factory(engine)
    return ModerationDesk(lambda: SqlUnitOfWork(session_factory))


def get_moderation_desk(request: Request) -> ModerationDesk:
    """The front page of the desk of the app, made at its first use.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    state = request.app.state
    desk: ModerationDesk | None = state.moderation_desk
    if desk is None:
        desk = build_moderation_desk(state.engine, state.settings)
        if desk is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.moderation_desk = desk
    return desk


def get_review(request: Request) -> ReviewContributions:
    """The moderation of the app, made at its first use: the API starts without it.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    review: ReviewContributions | None = request.app.state.review
    if review is None:
        state = request.app.state
        review = build_review(state.engine, state.settings, state.mailer)
        if review is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.review = review
    return review


def build_review_batches(
    engine: AsyncEngine, settings: Settings, mailer: Mailer
) -> ReviewBatches | None:
    """The desk of the batches of entries (S37): it writes their lines with the registry of
    publishers, and tells the importers and the notifiers by mail. None without the key of the
    addresses, or while the registry cannot be read."""
    cipher = settings_cipher(settings)
    if cipher is None:
        return None
    try:
        publishers = load_publishers(settings.registry_dir / PUBLISHERS_FILE)
    except RegistryError:
        return None
    session_factory = create_session_factory(engine)

    def uow_factory() -> UnitOfWork:
        return SqlUnitOfWork(session_factory)

    def now() -> datetime:
        return datetime.now(UTC)

    return ReviewBatches(
        uow_factory,
        writer=EntryWriter(publishers={publisher.domain: publisher for publisher in publishers}),
        engine_version=version("paroles"),
        clock=now,
        notifier=DecisionNotifier(
            uow_factory, cipher, mailer, site_url=settings.public_site_url, clock=now, log=_log
        ),
        cipher=cipher,
        log=_log,
    )


def get_review_batches(request: Request) -> ReviewBatches:
    """The desk of the batches of the app, made at its first use: the API starts without it.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    desk: ReviewBatches | None = request.app.state.review_batches
    if desk is None:
        state = request.app.state
        desk = build_review_batches(state.engine, state.settings, state.mailer)
        if desk is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.review_batches = desk
    return desk


def build_review_imports(engine: AsyncEngine, settings: Settings) -> ReviewImports | None:
    """The desk of the entries of an import (S35b): it writes them with the registry of
    publishers, and tells no one. None while the registry cannot be read."""
    try:
        publishers = load_publishers(settings.registry_dir / PUBLISHERS_FILE)
    except RegistryError:
        return None
    session_factory = create_session_factory(engine)
    return ReviewImports(
        lambda: SqlUnitOfWork(session_factory),
        writer=EntryWriter(publishers={publisher.domain: publisher for publisher in publishers}),
        clock=lambda: datetime.now(UTC),
        log=_log,
    )


def get_review_imports(request: Request) -> ReviewImports:
    """The desk of the entries of an import, made at its first use.

    Raises:
        HTTPException: 503 while it cannot be made.
    """
    state = request.app.state
    desk: ReviewImports | None = state.review_imports
    if desk is None:
        desk = build_review_imports(state.engine, state.settings)
        if desk is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Moderation is not available on this server."
            )
        state.review_imports = desk
    return desk


def build_import_batches(engine: AsyncEngine, settings: Settings) -> ImportBatches | None:
    """The uploads of files of entries (S37): they read the registry of publishers (a line's
    publisher is its page's). None while the registry cannot be read."""
    try:
        publishers = load_publishers(settings.registry_dir / PUBLISHERS_FILE)
    except RegistryError:
        return None
    session_factory = create_session_factory(engine)
    return ImportBatches(
        lambda: SqlUnitOfWork(session_factory),
        publishers=RegisteredPublishers(publishers),
        max_quote_chars=settings.contribution_max_quote_chars,
        max_entries=settings.import_upload_max_entries,
        max_errors=settings.import_upload_max_errors,
        limit=settings.import_upload_limit,
        window_s=settings.import_upload_window_s,
    )


def get_import_batches(request: Request) -> ImportBatches:
    """The uploads of the app, made at their first use: the API starts without them.

    Raises:
        HTTPException: 503 while they cannot be made.
    """
    batches: ImportBatches | None = request.app.state.import_batches
    if batches is None:
        state = request.app.state
        batches = build_import_batches(state.engine, state.settings)
        if batches is None:
            raise HTTPException(
                HTTPStatus.SERVICE_UNAVAILABLE, detail="Uploads are not available on this server."
            )
        state.import_batches = batches
    return batches


def get_session_token(request: Request) -> str | None:
    """The token the session cookie holds, if the browser sent one."""
    settings: Settings = request.app.state.settings
    return request.cookies.get(settings.session_cookie_name)


def get_method_in_use(request: Request) -> MethodVersion | None:
    """The method a search started now would be stored with; None without the search models."""
    claims: SearchClaim | None = request.app.state.search_claim
    return None if claims is None else claims.method


def get_search_claim(request: Request) -> SearchClaim:
    """The claim search of the app.

    Raises:
        HTTPException: 503 if the app was started without its models.
    """
    claims: SearchClaim | None = request.app.state.search_claim
    if claims is None:
        raise HTTPException(
            HTTPStatus.SERVICE_UNAVAILABLE, detail="Claim search is not available on this server."
        )
    return claims


def get_settings_of(request: Request) -> Settings:
    """The settings the app was built with."""
    settings: Settings = request.app.state.settings
    return settings


def get_client_fingerprint(request: Request) -> str:
    """The keyed hash of the client's address (an IPv6 address by its /64): the address itself
    is never kept.

    Behind the reverse proxy, uvicorn takes the address from ``X-Forwarded-For`` only if the
    proxy's address is trusted (``--forwarded-allow-ips``, docs/ops/dev.md).
    """
    address = request.client.host if request.client is not None else "unknown"
    salt: str = request.app.state.fingerprint_salt
    return client_fingerprint(address, salt=salt)
