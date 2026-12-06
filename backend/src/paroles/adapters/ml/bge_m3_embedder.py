# SPDX-License-Identifier: AGPL-3.0-or-later
"""BGE-M3 (MIT), dense vectors only: the challenger of Qwen3 (ADR-0004, ADR-0013).

The hidden state of the first token (CLS), normalized, as FlagEmbedding computes it. Queries
need no instruction.
"""

from paroles.adapters.ml.transformers_embedder import TransformersEmbedder

REPOSITORY = "BAAI/bge-m3"
DIMENSIONS = 1024


def bge_m3_embedder(*, revision: str, device: str, max_tokens: int) -> TransformersEmbedder:
    return TransformersEmbedder(
        repository=REPOSITORY,
        revision=revision,
        dimensions=DIMENSIONS,
        pooling="cls",
        device=device,
        max_tokens=max_tokens,
    )
