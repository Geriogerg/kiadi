# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every embedder passes the same suite (roadmap S07, docs/04-quality.md §4.4).

The hashing fake runs everywhere; the real models load their weights (``ml``, run locally:
``uv run pytest -m ml``). Synthetic French text only.
"""

import math
from collections.abc import Iterator
from typing import Any

import pytest

from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
TEXTS = [
    "Le conseil municipal a voté le budget de la piscine.",
    "Nous devons repousser l'âge de départ à la retraite de deux ans.",
    "La forêt domaniale sera replantée après la tempête.",
]


@pytest.fixture(
    scope="module",
    params=[
        "hashing",
        pytest.param("qwen3-embedding-0.6b", marks=pytest.mark.ml),
        pytest.param("bge-m3", marks=pytest.mark.ml),
    ],
)
def embedder(request: pytest.FixtureRequest) -> Iterator[Any]:
    if request.param == "hashing":
        yield request.getfixturevalue("hashing_embedder")()
        return
    from paroles.adapters.ml.embedders import load_embedder  # noqa: PLC0415

    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]
    yield load_embedder(settings, name=request.param, device="cpu")


def norm(vector: Any) -> float:
    return math.sqrt(sum(x * x for x in vector))


def cosine(a: Any, b: Any) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (norm(a) * norm(b))


# T11
def test_one_vector_per_document_in_order_of_the_announced_size(embedder: Any) -> None:
    vectors = embedder.embed_documents(TEXTS)

    assert len(vectors) == len(TEXTS)
    assert {len(vector) for vector in vectors} == {embedder.dimensions}
    for text, vector in zip(TEXTS, vectors, strict=True):
        assert embedder.embed_documents([text])[0] == pytest.approx(vector, abs=1e-3)


# T12
def test_vectors_have_unit_length(embedder: Any) -> None:
    for vector in [*embedder.embed_documents(TEXTS), embedder.embed_query(TEXTS[1])]:
        assert norm(vector) == pytest.approx(1.0, abs=1e-3)


# T13
def test_same_text_same_vector_alone_or_in_a_batch(embedder: Any) -> None:
    alone = embedder.embed_documents([TEXTS[0]])[0]
    padded = embedder.embed_documents([TEXTS[0], " ".join(TEXTS) * 3])[0]

    assert embedder.embed_documents([TEXTS[0]])[0] == alone
    assert cosine(alone, padded) >= 0.999


# T14
def test_no_document_gives_no_vector(embedder: Any) -> None:
    assert embedder.embed_documents([]) == []


# T15
def test_a_query_is_closer_to_a_passage_on_its_subject(embedder: Any) -> None:
    query, *_ = [embedder.embed_query("L'âge de départ à la retraite")]
    budget, retirement, forest = embedder.embed_documents(TEXTS)

    assert cosine(query, retirement) > max(cosine(query, budget), cosine(query, forest))


def test_model_id_names_the_weights(embedder: Any) -> None:
    repository, _, revision = embedder.model_id.partition("@")

    assert repository
    assert revision
