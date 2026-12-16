# SPDX-License-Identifier: AGPL-3.0-or-later
"""The composition root of the served API (roadmap S11, S32): it loads the models of the settings.

No model is loaded nor called: the embedder and the NLI model load their weights on first use only.
"""

from typing import Any

import pytest

from paroles import asgi
from paroles.adapters.ml.nli_stance import REPOSITORY
from paroles.adapters.observability.langfuse import LangfuseTracer
from paroles.domain.errors import ConfigurationError
from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@127.0.0.1:5432/paroles_test"
APP_URL = "postgresql+psycopg://paroles_app:not-a-real-password@127.0.0.1:5432/paroles_test"


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, database_url=DB_URL, app_database_url=APP_URL, **values)


@pytest.fixture
def ml_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ``ml`` extra counts as installed (it is not in CI): nothing here imports it."""
    monkeypatch.setattr(asgi, "find_spec", lambda name: object())


def no_mistral(monkeypatch: pytest.MonkeyPatch) -> None:
    """Building a Mistral client fails the test: nothing of Mistral may be built."""

    def refused(*_: Any, **__: Any) -> Any:
        raise AssertionError("a Mistral client was built")

    monkeypatch.setattr(asgi, "mistral_stance", refused)
    monkeypatch.setattr(asgi, "mistral_summary", refused)
    monkeypatch.setattr(asgi, "llm_tracer", refused)


# S11-T55, S32-T3: without any key, the passages are classified by the local NLI model, at its
# pinned revision, on the device of the settings; no summary is written, nothing is paid.
@pytest.mark.usefixtures("ml_extra")
async def test_by_default_the_app_classifies_with_the_local_nli_model_and_writes_no_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PAROLES_MISTRAL_API_KEY", raising=False)
    no_mistral(monkeypatch)
    built: list[dict[str, Any]] = []
    nli = asgi.NliStanceClassifier

    def keeping(**options: Any) -> Any:
        built.append(options)
        return nli(**options)

    monkeypatch.setattr(asgi, "NliStanceClassifier", keeping)
    given = settings(nli_device="mps")

    app = asgi.create_app(given)

    method = app.state.search_claim.method
    assert method.embedder.startswith("Qwen/Qwen3-Embedding-0.6B@")
    assert method.reranker is None
    assert method.stance is not None
    assert method.stance.engine == "nli"
    assert method.stance.engine_version == f"{REPOSITORY}@{given.nli_revision}"
    assert method.summary is None
    assert built == [{"revision": given.nli_revision, "device": "mps"}]
    assert app.state.claim_models.paid_classifier is False
    await app.state.engine.dispose()


# S32-T4: a key left in .env turns nothing back on (ADR-0030): the engines are chosen by name.
@pytest.mark.usefixtures("ml_extra")
def test_a_mistral_key_alone_turns_nothing_on(monkeypatch: pytest.MonkeyPatch) -> None:
    no_mistral(monkeypatch)

    models = asgi.claim_models(settings(mistral_api_key="not-a-real-mistral-key"))

    assert models is not None
    assert models.classifier is not None
    assert models.classifier.engine == "nli"
    assert models.writer is None


# S32-T5
@pytest.mark.usefixtures("ml_extra")
def test_the_engine_none_leaves_the_passages_unclassified(monkeypatch: pytest.MonkeyPatch) -> None:
    no_mistral(monkeypatch)

    models = asgi.claim_models(settings(stance_engine="none"))

    assert models is not None
    assert (models.classifier, models.writer) == (None, None)


# S32-T6: asked for by name, Mistral without its key is a mistake: the API does not start.
@pytest.mark.usefixtures("ml_extra")
@pytest.mark.parametrize("engine", ["stance_engine", "summary_engine"])
def test_a_mistral_engine_without_its_key_stops_the_app(
    monkeypatch: pytest.MonkeyPatch, engine: str
) -> None:
    monkeypatch.delenv("PAROLES_MISTRAL_API_KEY", raising=False)
    no_mistral(monkeypatch)

    with pytest.raises(ConfigurationError, match="PAROLES_MISTRAL_API_KEY"):
        asgi.claim_models(settings(**{engine: "mistral"}))


# S11, S32-T5: the LLM layer turns Mistral back on by name, with its key.
@pytest.mark.usefixtures("ml_extra")
async def test_the_mistral_engines_classify_and_summarize_when_named() -> None:
    app = asgi.create_app(
        settings(
            mistral_api_key="not-a-real-mistral-key",
            stance_engine="mistral",
            summary_engine="mistral",
        )
    )

    method = app.state.search_claim.method
    assert method.stance is not None
    assert method.summary is not None
    assert (method.stance.engine, method.summary.engine) == ("mistral", "mistral")
    assert method.stance.prompt_version.startswith("stance_v2@")
    assert method.summary.prompt_version.startswith("summary_v1@")
    assert app.state.claim_models.paid_classifier is True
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

    mistral = {
        "mistral_api_key": "not-a-real-mistral-key",
        "stance_engine": "mistral",
        "summary_engine": "mistral",
    }
    silent = asgi.claim_models(settings(**mistral))
    traced = asgi.claim_models(
        settings(
            **mistral,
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
