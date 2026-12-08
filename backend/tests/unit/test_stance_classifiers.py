# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the stance classifier a config names (roadmap S10, ADR-0017). No network, no model."""

import json

import httpx

from paroles.adapters.ml.stance_classifiers import build_stance_classifier
from paroles.domain.eval_stance import StanceConfig
from paroles.domain.stance import StanceInput
from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
SETTINGS = Settings(
    _env_file=None,
    database_url=DB_URL,
    mistral_api_key="not-a-real-mistral-key",
)
PASSAGE = StanceInput(text="Nous replanterons la forêt domaniale.")


# S10-T29
def test_each_baseline_config_builds_its_baseline_without_loading_a_model() -> None:
    majority = build_stance_classifier(
        StanceConfig(name="majority", classifier="majority", majority_label="contradicts"),
        SETTINGS,
    )
    nli = build_stance_classifier(StanceConfig(name="nli", classifier="nli", margin=0.1), SETTINGS)

    assert (majority.engine, majority.prompt_version) == ("majority", "always-contradicts")
    assert nli.engine == "nli"
    assert nli.engine_version.endswith(f"@{SETTINGS.nli_revision}")
    assert nli.prompt_version == "nli-3way@off0.5-margin0.1"


async def test_a_mistral_config_sends_its_model_and_effort_and_bills_its_prices() -> None:
    sent: list[dict[str, object]] = []

    def mistral(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        content = '{"evidence": "", "label": "off_topic", "flags": [], "confidence": 0.9}'
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000},
            },
        )

    config = StanceConfig(
        name="mistral-large-zero",
        classifier="mistral",
        model="mistral-large-4-0",
        prices={"input_eur_per_mtok": 0.5, "output_eur_per_mtok": 1.5},
        examples=False,
        reasoning_effort="low",
    )
    classifier = build_stance_classifier(config, SETTINGS, transport=httpx.MockTransport(mistral))

    outcome = await classifier.classify("L'orateur veut replanter la forêt", PASSAGE)
    await classifier.aclose()

    assert (sent[0]["model"], sent[0]["reasoning_effort"]) == ("mistral-large-4-0", "low")
    assert outcome.usage.cost_eur == 2.0
    assert classifier.engine_version == "mistral-large-4-0"
    assert classifier.prompt_version.startswith("stance_v2-zero@")
