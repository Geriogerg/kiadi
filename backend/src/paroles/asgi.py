# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API as served: ``uvicorn paroles.asgi:create_app --factory`` (roadmap S11, S32).

The composition root: it loads the models the settings name and hands them to the API, which
never imports the ML adapters itself (import-linter). The embedder, the reranker and the NLI
model load their weights on first use. The settings name the engines (ADR-0030): by default the
local NLI model classifies the passages and no summary is written, so a search sends nothing
out of the machine and costs nothing. Mistral classifies or writes only when named, with its
key; with the settings of Langfuse, each of its calls is traced (what it cost, never its text).
"""

from importlib.util import find_spec

import structlog
from fastapi import FastAPI

from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.mistral_stance import mistral_stance
from paroles.adapters.ml.mistral_summary import mistral_summary
from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.adapters.ml.rerankers import load_reranker
from paroles.adapters.observability.langfuse import llm_tracer
from paroles.api.app import create_app as create_api
from paroles.api.deps import ClaimModels
from paroles.domain.errors import ConfigurationError
from paroles.logging import configure_logging
from paroles.ports.stance import StanceClassifier
from paroles.ports.tracing import LlmTracer
from paroles.settings import Settings, get_settings

logger = structlog.get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """The API with the models of ``settings`` (default: the process-wide settings)."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    return create_api(settings, claims=claim_models(settings))


def claim_models(settings: Settings) -> ClaimModels | None:
    """The models of the claim search; None without the ``ml`` extra (torch, transformers).

    Raises:
        ConfigurationError: If an engine is Mistral and its key is not set.
    """
    if find_spec("torch") is None:
        logger.warning("claim_search_unavailable", reason="the ml extra is not installed")
        return None
    engines = {"stance": settings.stance_engine, "summary": settings.summary_engine}
    if "mistral" in engines.values() and settings.mistral_api_key is None:
        named = [name for name, engine in engines.items() if engine == "mistral"]
        raise ConfigurationError(
            f"the {' and '.join(named)} engine is mistral: it needs PAROLES_MISTRAL_API_KEY "
            "(or PAROLES_STANCE_ENGINE=nli, PAROLES_SUMMARY_ENGINE=none)"
        )
    # One tracer for both: the calls of a search leave together, in the trace of its request.
    tracer = llm_tracer(settings) if "mistral" in engines.values() else None
    classifier = _classifier(settings, tracer)
    writer = None
    if settings.summary_engine == "mistral":
        writer = mistral_summary(settings, tracer=tracer)
    return ClaimModels(
        embedder=load_embedder(settings),
        reranker=load_reranker(settings),
        classifier=classifier,
        writer=writer,
        paid_classifier=settings.stance_engine == "mistral",
    )


def _classifier(settings: Settings, tracer: LlmTracer | None) -> StanceClassifier | None:
    match settings.stance_engine:
        case "nli":
            return NliStanceClassifier(revision=settings.nli_revision, device=settings.nli_device)
        case "mistral":
            return mistral_stance(settings, tracer=tracer)
        case "none":
            logger.warning("claim_search_unclassified", reason="PAROLES_STANCE_ENGINE is none")
            return None
