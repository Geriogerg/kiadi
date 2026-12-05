# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from paroles.adapters.db.session import create_engine
from paroles.api import health, statements
from paroles.api.errors import register_error_handlers
from paroles.api.middleware import REQUEST_ID_HEADER, log_requests
from paroles.logging import configure_logging
from paroles.settings import Settings, get_settings


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API. ``settings`` defaults to the process-wide settings."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="paroles API", version=version("paroles"), lifespan=_lifespan)
    # The engine connects lazily: creating it here opens no connection.
    app.state.engine = create_engine(settings)

    app.middleware("http")(log_requests)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api_cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(statements.router)
    return app
