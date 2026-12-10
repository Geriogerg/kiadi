# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API as served: ``uvicorn paroles.asgi:create_app --factory`` (roadmap S11).

The composition root: it loads the models the settings name and hands them to the API, which
never imports the ML adapters itself (import-linter). The embedder and the reranker load their
weights on first use; the Mistral classifier and summary writer need a key, and without one
the passages of a search are streamed unclassified, with no summary. With the settings of
Langfuse, each of their calls is traced (what it cost, never its text).
"""

from importlib.util import find_spec

import structlog
from fastapi import FastAPI

from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.mistral_stance import mistral_stance
from paroles.adapters.ml.mistral_summary import mistral_summary
from paroles.adapters.ml.rerankers import load_reranker
from paroles.adapters.observability.langfuse import llm_tracer
from paroles.api.app import create_app as create_api
from paroles.api.deps import ClaimModels
from paroles.logging import configure_logging
from paroles.settings import Settings, get_settings

logger = structlog.get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """The API with the models of ``settings`` (default: the process-wide settings)."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    return create_api(settings, claims=claim_models(settings))


def claim_models(settings: Settings) -> ClaimModels | None:
    """The models of the claim search; None without the ``ml`` extra (torch, transformers)."""
    if find_spec("torch") is None:
        logger.warning("claim_search_unavailable", reason="the ml extra is not installed")
        return None
    if settings.mistral_api_key is None:
        logger.warning("claim_search_without_llm", reason="PAROLES_MISTRAL_API_KEY is not set")
        return ClaimModels(embedder=load_embedder(settings), reranker=load_reranker(settings))
    # One tracer for both: the calls of a search leave together, in the trace of its request.
    tracer = llm_tracer(settings)
    return ClaimModels(
        embedder=load_embedder(settings),
        reranker=load_reranker(settings),
        classifier=mistral_stance(settings, tracer=tracer),
        writer=mistral_summary(settings, tracer=tracer),
    )
