# SPDX-License-Identifier: AGPL-3.0-or-later
"""A claim search: a hypothesis tested against one person's passages (roadmap S11)."""

import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from paroles.domain.conclusion import CONCLUSION_VERSION
from paroles.domain.search import RETRIEVAL_VERSION


def client_fingerprint(address: str, *, salt: str) -> str:
    """A keyed hash (HMAC-SHA256, hexadecimal) of the client's address: what the rate limit
    counts by, and all that is kept of the address (30 days, docs/legal/retention.md)."""
    return hmac.new(salt.encode("utf-8"), address.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass(frozen=True, slots=True)
class LlmSystem:
    """The exact system behind a model's output: what every stored output is keyed by."""

    engine: str
    engine_version: str
    prompt_version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class MethodVersion:
    """Everything that shapes a search's result, stored with the search and named in the
    ``X-Method-Version`` header by its digest.

    ``stance`` is None when no classifier is configured (passages stay unclassified), and
    ``summary`` when no summary writer is. ``reranker`` is None when none reorders the passages.
    """

    embedder: str
    reranker: str | None
    passages: int
    stance: LlmSystem | None
    min_confidence: float | None
    conclusion_minimum: int
    summary: LlmSystem | None
    retrieval: str = RETRIEVAL_VERSION
    conclusion: str = CONCLUSION_VERSION

    def as_dict(self) -> dict[str, Any]:
        """The method as stored (``claim_query.method_version``) and shown."""
        return {
            "retrieval": self.retrieval,
            "embedder": self.embedder,
            "reranker": self.reranker,
            "passages": self.passages,
            "stance": None if self.stance is None else asdict(self.stance),
            "min_confidence": self.min_confidence,
            "conclusion": self.conclusion,
            "conclusion_minimum": self.conclusion_minimum,
            "summary": None if self.summary is None else asdict(self.summary),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MethodVersion":
        """The method :meth:`as_dict` gave."""
        stance, summary = data["stance"], data["summary"]
        return cls(
            retrieval=data["retrieval"],
            embedder=data["embedder"],
            reranker=data["reranker"],
            passages=data["passages"],
            stance=None if stance is None else LlmSystem(**stance),
            min_confidence=data["min_confidence"],
            conclusion=data["conclusion"],
            conclusion_minimum=data["conclusion_minimum"],
            summary=None if summary is None else LlmSystem(**summary),
        )

    @property
    def digest(self) -> str:
        """12 hexadecimal digits of the SHA-256 of the method: equal methods, equal digests."""
        canonical = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
