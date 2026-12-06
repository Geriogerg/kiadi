# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qwen3-Embedding-0.6B (Apache 2.0): the default embedder (ADR-0004, ADR-0013).

Last-token pooling with left padding; the tokenizer of the pinned revision adds the end token
itself. Queries carry a one-sentence instruction in English, as the model card recommends;
documents carry none, so changing the instruction never calls for a new index.
"""

import hashlib
from pathlib import Path

from paroles.adapters.ml.transformers_embedder import TransformersEmbedder

REPOSITORY = "Qwen/Qwen3-Embedding-0.6B"
DIMENSIONS = 1024
_PROMPT = Path(__file__).parent / "prompts" / "qwen3_embedding_query_v1.md"


def qwen3_embedder(*, revision: str, device: str, max_tokens: int) -> TransformersEmbedder:
    content = _PROMPT.read_bytes()
    instruction = content.decode("utf-8").strip()
    return TransformersEmbedder(
        repository=REPOSITORY,
        revision=revision,
        dimensions=DIMENSIONS,
        pooling="last_token",
        device=device,
        max_tokens=max_tokens,
        # The model card's format, with no space after "Query:".
        query_prefix=f"Instruct: {instruction}\nQuery:",
        query_prompt_version=f"{_PROMPT.stem}@{hashlib.sha256(content).hexdigest()[:8]}",
    )
