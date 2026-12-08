# SPDX-License-Identifier: AGPL-3.0-or-later
"""The passage search names the models it runs: they belong to a claim search's method (S11)."""

from typing import Any

from paroles.application.search_passages import SearchPassages


def no_database() -> Any:
    raise AssertionError("naming the models reads no database")


# S11 (method of a search)
def test_the_passage_search_names_the_exact_models_it_runs(
    hashing_embedder: Any, overlap_reranker: Any
) -> None:
    embedder, reranker = hashing_embedder(), overlap_reranker()

    plain = SearchPassages(no_database, embedder)
    reranked = SearchPassages(no_database, embedder, reranker=reranker)

    assert (plain.embedder_id, plain.reranker_id) == (embedder.model_id, None)
    assert reranked.embedder_id == embedder.model_id
    assert reranked.reranker_id == reranker.model_id
    # An instruction given to a model changes what it finds: it is part of the name.
    embedder.query_prompt_version, reranker.prompt_version = "query@1", "instruct@1"
    assert plain.embedder_id == f"{embedder.model_id}+query@1"
    assert reranked.reranker_id == f"{reranker.model_id}+instruct@1"
