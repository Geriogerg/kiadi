# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qwen3-Reranker-0.6B (Apache 2.0): the challenger of bge-reranker-v2-m3 (ADR-0004, S09).

A causal language model asked, for each pair, whether the document meets the query: the score
is the probability of "yes". The prefix and suffix are those of the model card; the one-sentence
instruction is versioned in ``prompts/``, the same task as the query instruction of the Qwen3
embedder.
"""

import hashlib
from pathlib import Path

from paroles.adapters.ml.transformers_reranker import YesNoReranker

REPOSITORY = "Qwen/Qwen3-Reranker-0.6B"
PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query "
    'and the Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n'
    "<|im_start|>user\n"
)
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
_PROMPT = Path(__file__).parent / "prompts" / "qwen3_reranker_instruction_v1.md"


def qwen3_reranker(*, revision: str, device: str, max_tokens: int) -> YesNoReranker:
    content = _PROMPT.read_bytes()
    return YesNoReranker(
        repository=REPOSITORY,
        revision=revision,
        device=device,
        max_tokens=max_tokens,
        prompt_version=f"{_PROMPT.stem}@{hashlib.sha256(content).hexdigest()[:8]}",
        instruction=content.decode("utf-8").strip(),
        prefix=PREFIX,
        suffix=SUFFIX,
    )
