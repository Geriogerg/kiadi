# SPDX-License-Identifier: AGPL-3.0-or-later
"""The adapters give the scores of each model card's own example (roadmap S07).

Same weights, same pooling, same instruction format: if any differed, these scores would too.
"""

from typing import Any

import pytest

pytestmark = pytest.mark.ml


def similarities(queries: list[Any], documents: list[Any]) -> list[list[float]]:
    return [
        [sum(q * d for q, d in zip(query, doc, strict=True)) for doc in documents]
        for query in queries
    ]


def test_qwen3_gives_the_scores_of_its_model_card(embedder_named: Any) -> None:
    embedder = embedder_named("qwen3-embedding-0.6b")
    task = "Given a web search query, retrieve relevant passages that answer the query"
    queries = [
        f"Instruct: {task}\nQuery:{q}" for q in ("What is the capital of China?", "Explain gravity")
    ]
    documents = [
        "The capital of China is Beijing.",
        "Gravity is a force that attracts two bodies towards each other. It gives weight to "
        "physical objects and is responsible for the movement of planets around the sun.",
    ]

    # Queries are given already formatted, with the card's task instead of ours.
    scores = similarities(embedder.embed_documents(queries), embedder.embed_documents(documents))

    expected = [
        [0.7645568251609802, 0.14142508804798126],
        [0.13549736142158508, 0.5999549627304077],
    ]
    for row, expected_row in zip(scores, expected, strict=True):
        assert row == pytest.approx(expected_row, abs=0.01)


def test_bge_m3_gives_the_scores_of_its_model_card(embedder_named: Any) -> None:
    embedder = embedder_named("bge-m3")
    queries = ["What is BGE M3?", "Defination of BM25"]  # sic, as on the card
    documents = [
        "BGE M3 is an embedding model supporting dense retrieval, lexical matching and "
        "multi-vector interaction.",
        "BM25 is a bag-of-words retrieval function that ranks a set of documents based on the "
        "query terms appearing in each document",
    ]

    scores = similarities(
        [embedder.embed_query(q) for q in queries], embedder.embed_documents(documents)
    )

    for row, expected_row in zip(scores, [[0.6265, 0.3477], [0.3499, 0.678]], strict=True):
        assert row == pytest.approx(expected_row, abs=0.01)
