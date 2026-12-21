# SPDX-License-Identifier: AGPL-3.0-or-later
"""A claim search: a hypothesis tested against one person's passages (roadmap S11)."""

import hashlib
import hmac
import ipaddress
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from paroles.domain.conclusion import CONCLUSION_VERSION
from paroles.domain.entities import Passage
from paroles.domain.enums import SourceKind
from paroles.domain.ids import ClaimQueryId, PassageId, PersonId, TopicId
from paroles.domain.search import RETRIEVAL_VERSION, SearchFilters

# An IPv6 client holds a whole /64 and may draw a new address from it for each request.
IPV6_CLIENT_PREFIX = 64


def client_fingerprint(address: str, *, salt: str) -> str:
    """A keyed hash (HMAC-SHA256, hexadecimal) of the client's address: what the rate limit
    counts by, and all that is kept of the address (30 days, docs/legal/retention.md).

    An IPv4 address counts whole (also written as an IPv4-mapped IPv6 address); an IPv6 address
    by its /64 (roadmap R14). Anything else (no address) counts as written.
    """
    client = _client(address)
    return hmac.new(salt.encode("utf-8"), client.encode("utf-8"), hashlib.sha256).hexdigest()


def _client(address: str) -> str:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.IPv6Network((parsed, IPV6_CLIENT_PREFIX), strict=False))
    return str(parsed)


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
    # Statements of fewer words are left out of the search (R11, ADR-0021); 0 before R11.
    min_statement_words: int = 0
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
            "min_statement_words": self.min_statement_words,
            "summary": None if self.summary is None else asdict(self.summary),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MethodVersion":
        """The method :meth:`as_dict` gave (a method stored before R11 has no word minimum)."""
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
            min_statement_words=data.get("min_statement_words", 0),
            summary=None if summary is None else LlmSystem(**summary),
        )

    @property
    def digest(self) -> str:
        """12 hexadecimal digits of the SHA-256 of the method: equal methods, equal digests."""
        canonical = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def filters_as_dict(filters: SearchFilters) -> dict[str, Any]:
    """The filters of a search as stored (``claim_query.filters``): plain JSON, sorted sets."""
    return {
        "include_unverifiable": filters.include_unverifiable,
        "spoken_from": None if filters.spoken_from is None else filters.spoken_from.isoformat(),
        "spoken_to": None if filters.spoken_to is None else filters.spoken_to.isoformat(),
        "source_kinds": sorted(kind.value for kind in filters.source_kinds),
        "topic_ids": sorted(str(topic) for topic in filters.topic_ids),
    }


def filters_from_dict(data: Mapping[str, Any]) -> SearchFilters:
    """The filters :func:`filters_as_dict` gave; an empty object is no filter."""
    spoken_from, spoken_to = data.get("spoken_from"), data.get("spoken_to")
    return SearchFilters(
        include_unverifiable=bool(data.get("include_unverifiable", False)),
        spoken_from=None if spoken_from is None else date.fromisoformat(spoken_from),
        spoken_to=None if spoken_to is None else date.fromisoformat(spoken_to),
        source_kinds=frozenset(SourceKind(kind) for kind in data.get("source_kinds", [])),
        topic_ids=frozenset(TopicId(UUID(topic)) for topic in data.get("topic_ids", [])),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ClaimQuery:
    """A search as recorded: who it is about, the hypothesis as typed and normalized, its
    filters, the passages it found (best first) and the method that found and judges them.

    ``id`` is random (UUID v4): it is the share link, and must not tell when the search was
    made. ``client_fingerprint_hash`` is the keyed hash of the client's address (rate limit).
    ``created_at`` is set by the database.
    """

    id: ClaimQueryId
    person_id: PersonId
    hypothesis_raw: str
    hypothesis_norm: str
    hypothesis_hash: str
    filters: SearchFilters
    passage_ids: tuple[PassageId, ...]
    method: MethodVersion
    client_fingerprint_hash: str | None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageCard:
    """A passage as a search result shows it: its words and where they come from.

    ``spoken`` is the statement's date with only its known parts (2026, 2026-11, 2026-11-26);
    ``contributor`` is the handle of who contributed the statement (a bot for bulk imports);
    ``source_license`` is the licence of the source's text (``etalab-2.0`` for the Assemblée).
    """

    passage: Passage
    source_kind: SourceKind
    source_url: str
    source_title: str | None
    source_license: str | None
    spoken: str | None
    publisher: str | None
    contributor: str | None
    contributor_profile: bool = False  # whether the site shows the contributor's page
