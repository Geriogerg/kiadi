# SPDX-License-Identifier: AGPL-3.0-or-later
"""The composition root of the served API (roadmap S11): it loads the models of the settings.

No model is loaded nor called: the embedder loads its weights on first use only.
"""

from typing import Any

import pytest

from paroles import asgi
from paroles.adapters.observability.langfuse import LangfuseTracer
from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@127.0.0.1:5432/paroles_test"
APP_URL = "postgresql+psycopg://paroles_app:not-a-real-password@127.0.0.1:5432/paroles_test"


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, database_url=DB_URL, app_database_url=APP_URL, **values)


@pytest.fixture
def ml_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ``ml`` extra counts as installed (it is not in CI): nothing here imports it."""
    monkeypatch.setattr(asgi, "find_spec", lambda name: object())


# S11-T55
@pytest.mark.usefixtures("ml_extra")
async def test_the_asgi_factory_builds_the_app_without_a_mistral_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PAROLES_MISTRAL_API_KEY", raising=False)

    app = asgi.create_app(settings())

    method = app.state.search_claim.method
    assert method.embedder.startswith("Qwen/Qwen3-Embedding-0.6B@")
    assert (method.reranker, method.stance, method.summary) == (None, None, None)
    await app.state.engine.dispose()


@pytest.mark.usefixtures("ml_extra")
async def test_with_a_key_the_app_classifies_and_summarizes_with_mistral() -> None:
    app = asgi.create_app(settings(mistral_api_key="not-a-real-mistral-key"))

    method = app.state.search_claim.method
    assert method.stance is not None
    assert method.summary is not None
    assert (method.stance.engine, method.summary.engine) == ("mistral", "mistral")
    assert method.stance.prompt_version.startswith("stance_v2@")
    assert method.summary.prompt_version.startswith("summary_v1@")
    for client in (app.state.claim_models.classifier, app.state.claim_models.writer):
        await client.aclose()
    await app.state.engine.dispose()


async def test_without_the_ml_extra_the_claim_search_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(asgi, "find_spec", lambda name: None)

    app = asgi.create_app(settings(mistral_api_key="not-a-real-mistral-key"))

    assert app.state.search_claim is None  # answers 503, the rest of the API works
    await app.state.engine.dispose()


# S16-C7: one tracer for the whole search, so that its calls leave together and share a trace.
@pytest.mark.usefixtures("ml_extra")
async def test_the_app_traces_only_with_langfuse_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    given: list[Any] = []
    stance, summary = asgi.mistral_stance, asgi.mistral_summary

    def keeping(factory: Any) -> Any:
        def build(settings: Settings, **options: Any) -> Any:
            given.append(options.get("tracer"))
            return factory(settings, **options)

        return build

    monkeypatch.setattr(asgi, "mistral_stance", keeping(stance))
    monkeypatch.setattr(asgi, "mistral_summary", keeping(summary))

    silent = asgi.claim_models(settings(mistral_api_key="not-a-real-mistral-key"))
    traced = asgi.claim_models(
        settings(
            mistral_api_key="not-a-real-mistral-key",
            langfuse_secret_key="not-a-real-langfuse-key",
            langfuse_project_id="project-of-the-test",
        )
    )

    assert given[:2] == [None, None]
    assert isinstance(given[2], LangfuseTracer)
    assert given[3] is given[2]
    for models in (silent, traced):
        assert models is not None
        for client in (models.classifier, models.writer):
            assert client is not None
            await client.aclose()
