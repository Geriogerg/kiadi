# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI application factory."""

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from paroles.adapters.db.session import create_engine
from paroles.adapters.mail.build import build_mailer
from paroles.adapters.observability.errors import ErrorTracker
from paroles.adapters.observability.metrics import HttpMetrics
from paroles.api import (
    batch_desk,
    feedback,
    health,
    import_desk,
    imports,
    methodology,
    metrics,
    moderation,
    persons,
    replies,
    reports,
    statements,
    users,
)
from paroles.api.accounts import account_router, auth_router
from paroles.api.claims import router as claims_router
from paroles.api.contributions import persons_router as person_proposals_router
from paroles.api.contributions import router as contributions_router
from paroles.api.deps import (
    ClaimModels,
    build_accounts,
    build_contributions,
    build_intake,
    build_search_claim,
)
from paroles.api.errors import register_error_handlers
from paroles.api.middleware import REQUEST_ID_HEADER, log_requests
from paroles.api.openapi import ContractApp
from paroles.api.security import ClientSlots, LimitBody
from paroles.logging import configure_logging
from paroles.ports.mail import Mailer
from paroles.ports.person_directory import PersonDirectory
from paroles.settings import Settings, get_settings


def _operation_id(route: APIRoute) -> str:
    """The name of the route's function: the generated client names its operations after it."""
    return route.name


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    models: ClaimModels | None = app.state.claim_models
    if models is not None:
        for client in (models.classifier, models.writer):
            if client is not None:
                await client.aclose()
    wikidata: httpx.AsyncClient | None = app.state.directory_client
    if wikidata is not None:
        await wikidata.aclose()
    await app.state.engine.dispose()
    app.state.errors.close()


def create_app(
    settings: Settings | None = None,
    *,
    claims: ClaimModels | None = None,
    mailer: Mailer | None = None,
    errors: ErrorTracker | None = None,
    directory: PersonDirectory | None = None,
) -> FastAPI:
    """Build the API. ``settings`` defaults to the process-wide settings.

    ``claims`` are the models of the claim search, loaded by the composition root
    (``paroles.asgi``); without them, the claim search answers 503. ``mailer`` defaults to the
    one the settings name; without ``PAROLES_PII_KEY``, notices, requests for a right of
    reply and accounts answer 503, and accounts also without ``PAROLES_AUTH_SECRET``.
    ``errors`` defaults to the tracker the settings name (none without ``PAROLES_SENTRY_DSN``).
    ``directory``: Wikidata as the moderation of proposed persons reads it (S25); by default
    the real one, made at its first use.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    # The interactive documentation is a page with scripts from elsewhere: development only.
    pages = settings.env != "prod"
    app = ContractApp(
        title="paroles API",
        version=version("paroles"),
        lifespan=_lifespan,
        generate_unique_id_function=_operation_id,
        docs_url="/docs" if pages else None,
        redoc_url="/redoc" if pages else None,
    )
    app.state.settings = settings
    app.state.metrics = HttpMetrics()
    app.state.errors = errors or ErrorTracker(
        settings.sentry_dsn, environment=settings.env, release=f"paroles@{version('paroles')}"
    )
    # The engine connects lazily: creating it here opens no connection.
    app.state.engine = create_engine(settings)
    app.state.claim_models = claims
    app.state.search_claim = (
        None if claims is None else build_search_claim(app.state.engine, settings, claims)
    )
    mailer = build_mailer(settings) if mailer is None else mailer
    app.state.intake = build_intake(app.state.engine, settings, mailer)
    app.state.accounts = build_accounts(app.state.engine, settings, mailer)
    app.state.contributions = build_contributions(app.state.engine, settings)
    # The moderation (S25) is made at its first use: it reads the registry and the copies.
    app.state.mailer = mailer
    app.state.review = None
    app.state.import_batches = None  # made at its first use: it reads the registry (S37)
    app.state.review_batches = None  # the desk of the batches, as the review (S37)
    app.state.review_imports = None  # the desk of the entries of an import, as well (S35b)
    app.state.directory = directory
    app.state.directory_client = None  # the client of a Wikidata the app made, which it closes
    app.state.decide_persons = None
    app.state.appeal_desk = None
    app.state.report_desk = None
    app.state.feedback_desk = None
    app.state.moderation_desk = None
    salt = settings.fingerprint_salt
    app.state.fingerprint_salt = secrets.token_hex(32) if salt is None else salt.get_secret_value()
    app.state.stream_slots = ClientSlots(settings.claim_concurrent_streams)
    app.state.trusted_origins = settings.trusted_origins

    # Added from the innermost to the outermost: the body limit answers inside the request log.
    app.add_middleware(
        LimitBody,
        max_bytes=settings.max_body_bytes,
        larger={("POST", imports.UPLOAD_PATH): settings.import_upload_max_bytes},
    )
    app.middleware("http")(log_requests)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api_cors_origins,
        # What the site uses, and no more: it reads, and it posts JSON. With credentials: the
        # site sends the session cookie of an account (S19, ADR-0032), which only the routes of a
        # session read: the account's and its contributions' (S20, ADR-0033). The origins are
        # plain ones, never ``*`` (Settings), and the routes of a session that change something
        # also check the Origin (require_trusted_origin).
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        # What a browser page of another origin may read: the request id, when to retry,
        # the method of a search and where its result lives.
        expose_headers=[REQUEST_ID_HEADER, "Retry-After", "X-Method-Version", "Location"],
    )
    register_error_handlers(app)
    for router in (
        health.router,
        persons.router,
        statements.router,
        claims_router,
        feedback.router,
        reports.router,
        replies.router,
        auth_router,
        account_router,
        contributions_router,
        imports.router,
        person_proposals_router,
        users.router,
        moderation.router,
        batch_desk.router,
        import_desk.router,
        methodology.router,
        metrics.router,
    ):
        app.include_router(router)
    return app
