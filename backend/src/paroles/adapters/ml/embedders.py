# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choose an embedding model by name; each is built once per process (its model is large)."""

from collections.abc import Callable

from paroles.adapters.ml.bge_m3_embedder import bge_m3_embedder
from paroles.adapters.ml.qwen3_embedder import qwen3_embedder
from paroles.adapters.ml.transformers_embedder import TransformersEmbedder
from paroles.domain.errors import ConfigurationError
from paroles.settings import Settings

EMBEDDERS = ("qwen3-embedding-0.6b", "bge-m3")
_BUILT: dict[tuple[str, str, str, int], TransformersEmbedder] = {}


def load_embedder(
    settings: Settings, *, name: str | None = None, device: str | None = None
) -> TransformersEmbedder:
    """The embedder called ``name`` (default: the configured one), on ``device``."""
    name = name or settings.embedder
    device = device or settings.embedding_device
    builders: dict[str, tuple[Callable[..., TransformersEmbedder], str]] = {
        "qwen3-embedding-0.6b": (qwen3_embedder, settings.qwen3_embedding_revision),
        "bge-m3": (bge_m3_embedder, settings.bge_m3_revision),
    }
    if name not in builders:
        raise ConfigurationError(f"unknown embedder {name!r}: choose one of {', '.join(EMBEDDERS)}")
    build, revision = builders[name]
    key = (name, revision, device, settings.embedding_max_tokens)
    if key not in _BUILT:
        _BUILT[key] = build(
            revision=revision, device=device, max_tokens=settings.embedding_max_tokens
        )
    return _BUILT[key]
