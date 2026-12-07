# SPDX-License-Identifier: AGPL-3.0-or-later
"""bge-reranker-v2-m3 (Apache 2.0): the provisional reranker of ADR-0004 (S09).

A cross-encoder on XLM-RoBERTa: the query and the passage are read together and give one
logit. No instruction.
"""

from paroles.adapters.ml.transformers_reranker import CrossEncoderReranker

REPOSITORY = "BAAI/bge-reranker-v2-m3"


def bge_reranker(*, revision: str, device: str, max_tokens: int) -> CrossEncoderReranker:
    return CrossEncoderReranker(
        repository=REPOSITORY, revision=revision, device=device, max_tokens=max_tokens
    )
