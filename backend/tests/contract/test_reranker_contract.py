# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every reranker passes the same suite (roadmap S09, docs/04-quality.md §4.4).

The word-overlap fake runs everywhere; the real models load their weights (``ml``, run locally:
``uv run pytest -m ml``). Synthetic French text only.
"""

from collections.abc import Iterator
from typing import Any

import pytest

from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
QUERY = "Il faut repousser l'âge de départ à la retraite"
PASSAGES = [
    "Le conseil municipal a voté le budget de la piscine et des gymnases.",
    "Je propose de repousser progressivement l'âge légal de départ à la retraite à 64 ans.",
    "La forêt domaniale sera replantée après la tempête de l'hiver dernier.",
    "La retraite aux flambeaux du 14 juillet partira de la mairie à vingt et une heures.",
]


@pytest.fixture(
    scope="module",
    params=[
        "overlap",
        pytest.param("bge-reranker-v2-m3", marks=pytest.mark.ml),
        pytest.param("qwen3-reranker-0.6b", marks=pytest.mark.ml),
    ],
)
def reranker(request: pytest.FixtureRequest) -> Iterator[Any]:
    if request.param == "overlap":
        yield request.getfixturevalue("overlap_reranker")()
        return
    from paroles.adapters.ml.rerankers import load_reranker  # noqa: PLC0415

    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]  # pydantic-settings reads the rest from the environment
    yield load_reranker(settings, name=request.param, device="cpu")


# T16
def test_one_score_per_passage_in_order_alone_or_in_a_batch(reranker: Any) -> None:
    scores = reranker.score(QUERY, PASSAGES)

    assert len(scores) == len(PASSAGES)
    assert all(isinstance(score, float) for score in scores)
    for passage, score in zip(PASSAGES, scores, strict=True):
        assert reranker.score(QUERY, [passage])[0] == pytest.approx(score, abs=1e-3)


# T17
def test_no_passage_gives_no_score(reranker: Any) -> None:
    assert reranker.score(QUERY, []) == []


# T18
def test_a_passage_on_the_subject_scores_above_off_subject_ones(reranker: Any) -> None:
    budget, retirement, forest, torchlight = reranker.score(QUERY, PASSAGES)

    assert retirement > max(budget, forest, torchlight)


# T19
def test_model_id_names_the_weights(reranker: Any) -> None:
    repository, _, revision = reranker.model_id.partition("@")

    assert repository
    assert revision
