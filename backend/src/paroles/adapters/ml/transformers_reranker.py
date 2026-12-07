# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rerankers run locally with transformers and torch (roadmap S09, ADR-0016).

Like the embedders: the ``ml`` extra provides both libraries, imported only when a model is
first used; the model loads once per instance, at a pinned revision, from safetensors only.

- :class:`CrossEncoderReranker`: a sequence classifier with one logit per (query, passage)
  pair (bge-reranker-v2-m3); the score is its sigmoid, between 0 and 1.
- :class:`YesNoReranker`: a causal language model asked whether the passage meets the query
  (Qwen3-Reranker); the score is the probability of "yes" against "no" at the last token.
"""

import math
import threading
from collections.abc import Sequence
from typing import Any

from paroles.adapters.ml.transformers_embedder import resolve_device
from paroles.domain.errors import ConfigurationError

BATCH = 16


class _TransformersReranker:
    def __init__(
        self,
        *,
        repository: str,
        revision: str,
        device: str,
        max_tokens: int,
        prompt_version: str | None = None,
        batch: int = BATCH,
    ) -> None:
        self._repository = repository
        self._revision = revision
        self._device = device
        self._max_tokens = max_tokens
        self._prompt_version = prompt_version
        self._batch = batch
        self._lock = threading.Lock()
        self._loaded: tuple[Any, Any, Any] | None = None

    @property
    def model_id(self) -> str:
        return f"{self._repository}@{self._revision}"

    @property
    def prompt_version(self) -> str | None:
        return self._prompt_version

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        scores: list[float] = []
        for start in range(0, len(texts), self._batch):
            scores.extend(self._score(query, list(texts[start : start + self._batch])))
        return scores

    def _score(self, query: str, texts: list[str]) -> list[float]:
        raise NotImplementedError

    def _load(self) -> tuple[Any, Any, Any]:
        with self._lock:
            if self._loaded is None:
                self._loaded = self._load_once()
            return self._loaded

    def _load_once(self) -> tuple[Any, Any, Any]:
        try:
            import torch  # noqa: PLC0415 (optional dependency, loaded on first use)
            import transformers  # noqa: PLC0415
        except ImportError as exc:
            raise ConfigurationError(
                "rerankers need the ml extra: uv sync --all-groups --extra ml"
            ) from exc
        device = torch.device(resolve_device(self._device, torch))
        tokenizer = transformers.AutoTokenizer.from_pretrained(
            self._repository, revision=self._revision, padding_side=self._padding_side
        )
        model = getattr(transformers, self._model_class).from_pretrained(
            self._repository,
            revision=self._revision,
            # Half precision only on a CUDA GPU; full precision elsewhere.
            dtype=torch.float16 if device.type == "cuda" else torch.float32,
            use_safetensors=True,
        )
        model.to(device).eval()
        return tokenizer, model, device

    _model_class = "AutoModelForSequenceClassification"
    _padding_side = "right"


class CrossEncoderReranker(_TransformersReranker):
    def _score(self, query: str, texts: list[str]) -> list[float]:
        import torch  # noqa: PLC0415

        tokenizer, model, device = self._load()
        batch = tokenizer(
            [[query, text] for text in texts],
            padding=True,
            truncation=True,
            max_length=self._max_tokens,
            return_tensors="pt",
        ).to(device)
        with torch.inference_mode():
            logits = model(**batch).logits.view(-1).float().cpu().tolist()
        return [1 / (1 + math.exp(-logit)) for logit in logits]


class YesNoReranker(_TransformersReranker):
    """Args beyond the base: the instruction, and the text around each formatted pair."""

    _model_class = "AutoModelForCausalLM"
    _padding_side = "left"

    def __init__(self, *, instruction: str, prefix: str, suffix: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._instruction = instruction
        self._prefix = prefix
        self._suffix = suffix

    def pair_text(self, query: str, text: str) -> str:
        """What the model reads between the prefix and the suffix, as on the model card."""
        return f"<Instruct>: {self._instruction}\n<Query>: {query}\n<Document>: {text}"

    def _score(self, query: str, texts: list[str]) -> list[float]:
        import torch  # noqa: PLC0415

        tokenizer, model, device = self._load()
        prefix = tokenizer.encode(self._prefix, add_special_tokens=False)
        suffix = tokenizer.encode(self._suffix, add_special_tokens=False)
        encoded = tokenizer(
            [self.pair_text(query, text) for text in texts],
            padding=False,
            truncation="longest_first",
            return_attention_mask=False,
            max_length=self._max_tokens - len(prefix) - len(suffix),
        )
        encoded["input_ids"] = [prefix + ids + suffix for ids in encoded["input_ids"]]
        batch = tokenizer.pad(encoded, padding=True, return_tensors="pt").to(device)
        yes = tokenizer.convert_tokens_to_ids("yes")
        no = tokenizer.convert_tokens_to_ids("no")
        with torch.inference_mode():
            # Only the last position's scores over the vocabulary: all of them, for every
            # position of every pair, take gigabytes (out of memory on a Mac GPU).
            last = model(**batch, logits_to_keep=1, use_cache=False).logits[:, -1, :]
            pair = torch.stack([last[:, no], last[:, yes]], dim=1).float()
            scores: list[float] = torch.softmax(pair, dim=1)[:, 1].cpu().tolist()
        return scores
