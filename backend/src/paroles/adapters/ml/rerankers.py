# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choose a reranker by name; each is built once per process (its model is large)."""

from collections.abc import Callable

from paroles.adapters.ml.bge_reranker import bge_reranker
from paroles.adapters.ml.qwen3_reranker import qwen3_reranker
from paroles.domain.errors import ConfigurationError
from paroles.ports.reranker import Reranker
from paroles.settings import Settings

NONE = "none"
RERANKERS = ("bge-reranker-v2-m3", "qwen3-reranker-0.6b")
_BUILT: dict[tuple[str, str, str, int], Reranker] = {}


def load_reranker(
    settings: Settings, *, name: str | None = None, device: str | None = None
) -> Reranker | None:
    """The reranker called ``name`` (default: the configured one) on ``device``; None for none.

    Raises:
        ConfigurationError: If no reranker has that name.
    """
    name = name or settings.reranker
    if name == NONE:
        return None
    device = device or settings.reranker_device
    builders: dict[str, tuple[Callable[..., Reranker], str]] = {
        "bge-reranker-v2-m3": (bge_reranker, settings.bge_reranker_revision),
        "qwen3-reranker-0.6b": (qwen3_reranker, settings.qwen3_reranker_revision),
    }
    if name not in builders:
        raise ConfigurationError(
            f"unknown reranker {name!r}: choose {NONE} or one of {', '.join(RERANKERS)}"
        )
    build, revision = builders[name]
    key = (name, revision, device, settings.reranker_max_tokens)
    if key not in _BUILT:
        _BUILT[key] = build(
            revision=revision, device=device, max_tokens=settings.reranker_max_tokens
        )
    return _BUILT[key]
