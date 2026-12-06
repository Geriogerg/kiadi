# SPDX-License-Identifier: AGPL-3.0-or-later
"""Embedding models run locally with transformers and torch (roadmap S07, ADR-0013).

The optional ``ml`` extra provides both libraries; they are imported only when a model is
first used, so building an embedder (and importing this module) needs neither. The model is
loaded once per instance, at a pinned revision, from safetensors only (no pickled weights).
"""

import threading
from collections.abc import Sequence
from typing import Any, Literal

from paroles.domain.errors import ConfigurationError

Pooling = Literal["last_token", "cls"]


class TransformersEmbedder:
    """One embedding model of the Hugging Face Hub, its pooling and its query instruction.

    Args:
        repository: The model's repository on the Hub.
        revision: A commit of that repository: the exact weights.
        dimensions: The size of its vectors (checked against the model when it loads).
        pooling: ``last_token`` (the hidden state of the last token, with left padding) or
            ``cls`` (the hidden state of the first token).
        device: ``cpu``, ``mps``, ``cuda``, or ``auto`` for the first one available.
        max_tokens: Longer texts are cut.
        query_prefix: Text put before every query (documents get none).
        query_prompt_version: The version of that prefix, None without one.
    """

    def __init__(
        self,
        *,
        repository: str,
        revision: str,
        dimensions: int,
        pooling: Pooling,
        device: str,
        max_tokens: int,
        query_prefix: str = "",
        query_prompt_version: str | None = None,
    ) -> None:
        self._repository = repository
        self._revision = revision
        self._dimensions = dimensions
        self._pooling = pooling
        self._device = device
        self._max_tokens = max_tokens
        self._query_prefix = query_prefix
        self._query_prompt_version = query_prompt_version
        self._lock = threading.Lock()
        self._loaded: tuple[Any, Any, Any] | None = None

    @property
    def model_id(self) -> str:
        return f"{self._repository}@{self._revision}"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def query_prompt_version(self) -> str | None:
        return self._query_prompt_version

    def query_text(self, text: str) -> str:
        """What the model reads for a query: its prefix, then the query."""
        return self._query_prefix + text

    def embed_documents(self, texts: Sequence[str]) -> list[Sequence[float]]:
        return list(self._embed(list(texts)))

    def embed_query(self, text: str) -> Sequence[float]:
        return self._embed([self.query_text(text)])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        import torch  # noqa: PLC0415 (optional dependency, loaded on first use)

        tokenizer, model, device = self._load()
        batch = tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=self._max_tokens,
            return_tensors="pt",
        ).to(device)
        with torch.inference_mode():
            hidden = model(**batch).last_hidden_state
            pooled = self._pool(hidden, batch["attention_mask"])
            vectors = torch.nn.functional.normalize(pooled.float(), p=2, dim=1)
        result: list[list[float]] = vectors.cpu().tolist()
        return result

    def _pool(self, hidden: Any, attention_mask: Any) -> Any:
        if self._pooling == "cls":
            return hidden[:, 0]
        # Last token, as on the Qwen3-Embedding model card: with left padding it is the last
        # position; otherwise the last position that is not padding.
        import torch  # noqa: PLC0415

        if bool((attention_mask[:, -1].sum() == attention_mask.shape[0]).item()):
            return hidden[:, -1]
        lengths = attention_mask.sum(dim=1) - 1
        return hidden[torch.arange(hidden.shape[0], device=hidden.device), lengths]

    def _load(self) -> tuple[Any, Any, Any]:
        with self._lock:
            if self._loaded is None:
                self._loaded = self._load_once()
            return self._loaded

    def _load_once(self) -> tuple[Any, Any, Any]:
        try:
            import torch  # noqa: PLC0415
            from transformers import AutoModel, AutoTokenizer  # noqa: PLC0415
        except ImportError as exc:
            raise ConfigurationError(
                "embedding models need the ml extra: uv sync --all-groups --extra ml"
            ) from exc
        device = torch.device(_resolve_device(self._device, torch))
        tokenizer = AutoTokenizer.from_pretrained(
            self._repository,
            revision=self._revision,
            padding_side="left" if self._pooling == "last_token" else "right",
        )
        model = AutoModel.from_pretrained(
            self._repository,
            revision=self._revision,
            # Half precision only on a CUDA GPU; full precision elsewhere.
            dtype=torch.float16 if device.type == "cuda" else torch.float32,
            use_safetensors=True,
        )
        model.to(device).eval()
        size = int(model.config.hidden_size)
        if size != self._dimensions:
            raise ConfigurationError(
                f"{self.model_id} gives vectors of {size} dimensions, not {self._dimensions}"
            )
        return tokenizer, model, device


def _resolve_device(device: str, torch: Any) -> str:
    if device != "auto":
        return device
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"
