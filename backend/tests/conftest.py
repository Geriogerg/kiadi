# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
import math
import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence

import pytest
import structlog

from paroles.settings import Settings, get_settings

_WORD = re.compile(r"\w+")


class HashingEmbedder:
    """A deterministic stand-in for an embedding model, for tests without ML libraries.

    Each word of 4 letters or more, without accents and cut to 6 letters (a crude stem), adds
    +1 or -1 to one of ``dimensions`` coordinates chosen by its hash; the vector is then scaled
    to unit length. Texts that share words are close; it knows nothing of meaning.
    """

    def __init__(
        self,
        model_id: str = "test/hashing@1",
        dimensions: int = 1024,
        *,
        before_batch: Callable[[int], None] | None = None,
    ) -> None:
        self.model_id = model_id
        self.dimensions = dimensions
        self.query_prompt_version: str | None = None
        self.batches = 0
        self._before_batch = before_batch

    def _vector(self, text: str) -> list[float]:
        folded = unicodedata.normalize("NFKD", text.lower())
        folded = "".join(char for char in folded if not unicodedata.combining(char))
        vector = [0.0] * self.dimensions
        for word in _WORD.findall(folded):
            if len(word) < 4:
                continue
            digest = hashlib.blake2b(word[:6].encode(), digest_size=8).digest()
            value = int.from_bytes(digest, "big")
            vector[value % self.dimensions] += 1.0 if value >> 63 else -1.0
        norm = math.sqrt(sum(x * x for x in vector))
        if norm == 0:
            return [1.0] + [0.0] * (self.dimensions - 1)
        return [x / norm for x in vector]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if self._before_batch is not None:
            self._before_batch(self.batches)
        self.batches += 1
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def _stems(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    return {word[:6] for word in _WORD.findall(folded) if len(word) >= 4}


class OverlapReranker:
    """A deterministic stand-in for a reranker: the share of the query's words in the passage.

    Words as for :class:`HashingEmbedder` (4 letters or more, no accents, cut to 6). Records
    every call, so tests can see what it was asked to score.
    """

    def __init__(self, model_id: str = "test/overlap@1") -> None:
        self.model_id = model_id
        self.prompt_version: str | None = None
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        self.calls.append((query, list(texts)))
        wanted = _stems(query)
        if not wanted:
            return [0.0 for _ in texts]
        return [len(wanted & _stems(text)) / len(wanted) for text in texts]


@pytest.fixture(scope="session")
def overlap_reranker() -> type[OverlapReranker]:
    """The class of the fake reranker."""
    return OverlapReranker


@pytest.fixture(scope="session")
def hashing_embedder() -> type[HashingEmbedder]:
    """The class of the fake embedder: build one per model or failure scenario."""
    return HashingEmbedder


@pytest.fixture(scope="session", autouse=True)
def _ignore_dotenv_files() -> Iterator[None]:
    """Settings never read a .env file during tests, only the variables a test sets.

    A developer's .env (database addresses, the paroles_app password) would otherwise leak into
    the tests, including the commands they run (``paroles registry sync``, Alembic). Session-wide
    and autouse, so it is in place before any other fixture.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(Settings.model_config, "env_file", None)
        yield


@pytest.fixture(autouse=True)
def _isolate_global_state():
    """Each test starts with fresh cached settings and unconfigured logging."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
