# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every topic assigner passes the same suite (roadmap S14, docs/04-quality.md §4.4).

The centroid assigner runs on the hashing fake everywhere; with a real embedding model under
``ml`` (run locally: ``uv run pytest -m ml``). Synthetic French text only.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.sources.registry_files import load_topics
from paroles.domain.topics import Taxonomy
from paroles.ports.topics import TopicAssigner, TopicInput
from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
TEXTS = [
    "Il faut reculer l'âge de départ à la retraite pour sauver les pensions des retraités.",
    "La forêt domaniale sera replantée après la tempête.",
    "Les frais bancaires pèsent sur les clients qui dépassent leur découvert.",
]


@pytest.fixture(
    scope="module",
    params=["hashing", pytest.param("qwen3-embedding-0.6b", marks=pytest.mark.ml)],
)
def embedder(request: pytest.FixtureRequest) -> Iterator[Any]:
    if request.param == "hashing":
        yield request.getfixturevalue("hashing_embedder")()
        return
    from paroles.adapters.ml.embedders import load_embedder  # noqa: PLC0415

    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]
    yield load_embedder(settings, name=request.param, device="cpu")


@pytest.fixture(scope="module")
def assigner(embedder: Any) -> TopicAssigner:
    return CentroidTopicAssigner(embedder, TAXONOMY, threshold=0.3, margin=0.1)


@pytest.fixture(scope="module")
def passages(embedder: Any) -> list[TopicInput]:
    vectors = embedder.embed_documents(TEXTS)
    return [TopicInput(text, vector) for text, vector in zip(TEXTS, vectors, strict=True)]


def test_an_assigner_says_what_shapes_its_labels(assigner: TopicAssigner, embedder: Any) -> None:
    assert assigner.taxonomy is TAXONOMY
    assert assigner.embedding_model == embedder.model_id
    assert (assigner.threshold, assigner.margin) == (0.3, 0.1)


def test_one_decision_per_passage_in_order_among_the_taxonomy(
    assigner: TopicAssigner, passages: list[TopicInput]
) -> None:
    decisions = assigner.assign(passages)

    assert len(decisions) == len(passages)
    for decision in decisions:
        scored = (*decision.assigned, *decision.uncertain)
        slugs = [item.slug for item in scored]
        assert set(slugs) <= set(TAXONOMY.slugs)
        assert len(slugs) == len(set(slugs))  # a theme is sure or uncertain, never both
        assert all(-1.0001 <= item.score <= 1.0001 for item in scored)
        assert all(item.score >= 0.4 - 1e-9 for item in decision.assigned)
        assert all(0.2 - 1e-9 <= item.score < 0.4 for item in decision.uncertain)


def test_the_same_decision_alone_or_in_a_batch(
    assigner: TopicAssigner, passages: list[TopicInput]
) -> None:
    together = assigner.assign(passages)

    for passage, decision in zip(passages, together, strict=True):
        (alone,) = assigner.assign([passage])
        assert [item.slug for item in alone.assigned] == [item.slug for item in decision.assigned]
        assert [item.score for item in alone.assigned] == pytest.approx(
            [item.score for item in decision.assigned], abs=1e-3
        )
    assert assigner.assign([]) == []
