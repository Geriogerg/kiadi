# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import hashlib
import math
import re
import socket
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import pytest
import structlog

from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.errors import MailError
from paroles.domain.stance import (
    LlmUsage,
    StanceInput,
    StanceOutcome,
    StanceResult,
    locate_evidence,
)
from paroles.domain.summary import Summary, SummaryOutcome, SummaryPassage, SummarySentence
from paroles.ports.mail import Mail
from paroles.ports.topics import ArbiterOutcome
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


# A passage's scripted answer: (label, quote of the evidence or None, confidence), an error
# code, or an exception to raise.
Scripted = tuple[StanceLabel, str | None, float | None] | str | Exception


SCRIPTED_USAGE = LlmUsage(input_tokens=120, output_tokens=12, cost_eur=0.001, attempts=1)


class ScriptedStanceClassifier:
    """A deterministic stand-in for a stance classifier: answers from a script, by passage text.

    A passage not in the script is off topic. Records every call, and charges ``usage`` for
    each one, so tests can see what was asked and what it cost. With ``yields``, a call gives
    way to the other tasks that many times before it answers, as a real call takes time: two
    streams then overlap. ``called`` is set at the first call.
    """

    def __init__(
        self,
        script: Mapping[str, Scripted],
        *,
        flags: Mapping[str, tuple[StanceFlag, ...]] | None = None,
        engine: str = "test",
        engine_version: str = "scripted@1",
        prompt_version: str = "script@1",
        usage: LlmUsage = SCRIPTED_USAGE,
        yields: int = 0,
    ) -> None:
        self.script = dict(script)
        self.flags = dict(flags or {})
        self.engine = engine
        self.engine_version = engine_version
        self.prompt_version = prompt_version
        self.usage = usage
        self.yields = yields
        self.calls: list[tuple[str, StanceInput]] = []
        self.called = asyncio.Event()

    async def aclose(self) -> None:
        """Nothing to release."""

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        self.calls.append((hypothesis, passage))
        self.called.set()
        for _ in range(self.yields):
            await asyncio.sleep(0)
        entry = self.script.get(passage.text, (StanceLabel.OFF_TOPIC, None, 0.5))
        if isinstance(entry, Exception):
            raise entry
        if isinstance(entry, str):
            return StanceOutcome(result=None, error=entry, usage=self.usage)
        label, quote, confidence = entry
        evidence = None if quote is None else locate_evidence(passage.text, quote)
        if quote is not None and evidence is None:
            raise AssertionError(f"scripted evidence not in the passage: {quote!r}")
        result = StanceResult(
            label=label,
            flags=self.flags.get(passage.text, ()),
            confidence=confidence,
            evidence=evidence,
        )
        return StanceOutcome(result=result, error=None, usage=self.usage)


def cite_each_passage(passages: Sequence[SummaryPassage]) -> Summary:
    """A summary with one sentence per passage, citing it, quoting nothing (and no figure: a
    figure outside a quotation is refused)."""
    return Summary(
        tuple(
            SummarySentence(f"Un passage : {item.label}.", passage_ids=(item.passage_id,))
            for item in passages
        )
    )


SummaryAnswer = Callable[[Sequence[SummaryPassage]], Summary] | str | Exception


class ScriptedSummaryWriter:
    """A deterministic stand-in for a summary writer: answers ``answer(passages)``, an error code
    or an exception. Records every call and charges ``usage`` for each one."""

    def __init__(
        self,
        answer: SummaryAnswer = cite_each_passage,
        *,
        engine: str = "test",
        engine_version: str = "scripted@1",
        prompt_version: str = "summary@1",
        usage: LlmUsage = SCRIPTED_USAGE,
    ) -> None:
        self.answer = answer
        self.engine = engine
        self.engine_version = engine_version
        self.prompt_version = prompt_version
        self.usage = usage
        self.calls: list[tuple[str, list[SummaryPassage]]] = []

    async def aclose(self) -> None:
        """Nothing to release."""

    async def write(self, hypothesis: str, passages: Sequence[SummaryPassage]) -> SummaryOutcome:
        self.calls.append((hypothesis, list(passages)))
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, str):
            return SummaryOutcome(summary=None, error=self.answer, usage=self.usage)
        return SummaryOutcome(summary=self.answer(passages), error=None, usage=self.usage)


class ScriptedTopicArbiter:
    """A deterministic stand-in for the arbiter of themes: answers from a script, by passage.

    The script gives, for a passage, the slugs to keep, an error code, or an exception to
    raise; a passage not in the script keeps none of its candidates. Records every call (the
    passage and the slugs it was offered) and charges ``usage`` for each one.
    """

    engine = "scripted"
    engine_version = "scripted-1"
    prompt_version = "topics_test@1"

    def __init__(
        self,
        script: Mapping[str, frozenset[str] | str | Exception] | None = None,
        *,
        usage: LlmUsage = SCRIPTED_USAGE,
    ) -> None:
        self._script = dict(script or {})
        self._usage = usage
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.closed = False

    async def arbitrate(self, passage: str, candidates: Sequence[Any]) -> ArbiterOutcome:
        self.calls.append((passage, tuple(topic.slug for topic in candidates)))
        answer = self._script.get(passage, frozenset())
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            return ArbiterOutcome(chosen=None, error=answer, usage=self._usage)
        return ArbiterOutcome(chosen=answer, error=None, usage=self._usage)

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture(scope="session")
def scripted_arbiter() -> type[ScriptedTopicArbiter]:
    """The class of the fake arbiter of themes: build one per script."""
    return ScriptedTopicArbiter


class RecordingMailer:
    """A stand-in for a mail server: keeps what it was asked to send, sends nothing.

    While ``failing``, it refuses every message, as a server that cannot be reached.
    """

    def __init__(self, *, failing: bool = False) -> None:
        self.sent: list[Mail] = []
        self.failing = failing

    async def send(self, mail: Mail) -> None:
        if self.failing:
            raise MailError("the mail server did not take the message (test)")
        self.sent.append(mail)


@pytest.fixture(scope="session")
def recording_mailer() -> type[RecordingMailer]:
    """The class of the fake mailer: build one per test."""
    return RecordingMailer


@pytest.fixture(scope="session")
def scripted_summary() -> type[ScriptedSummaryWriter]:
    """The class of the fake summary writer: build one per answer."""
    return ScriptedSummaryWriter


@pytest.fixture(scope="session")
def scripted_stance() -> type[ScriptedStanceClassifier]:
    """The class of the fake stance classifier: build one per script."""
    return ScriptedStanceClassifier


@pytest.fixture(scope="session")
def overlap_reranker() -> type[OverlapReranker]:
    """The class of the fake reranker."""
    return OverlapReranker


@pytest.fixture(scope="session")
def hashing_embedder() -> type[HashingEmbedder]:
    """The class of the fake embedder: build one per model or failure scenario."""
    return HashingEmbedder


LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


class OutboundGuard:
    """Refuses every connection that would leave this machine, and records it (roadmap S32).

    It watches Python's own sockets: name lookups (``socket.getaddrinfo``, which asyncio uses
    too) and connections (``socket.socket.connect``); HTTP clients (httpx, requests) go through
    them. The loopback and the ``allowed`` hosts (the test database) stay open.
    """

    def __init__(self, allowed: frozenset[str]) -> None:
        self.allowed = allowed
        self.attempts: list[str] = []

    def check(self, host: object) -> None:
        name = host.decode() if isinstance(host, bytes) else str(host)
        if host is None or name in self.allowed:
            return
        self.attempts.append(name)
        raise OSError(f"no way out of this machine during the test (to {name})")


@pytest.fixture
def no_way_out(monkeypatch: pytest.MonkeyPatch) -> Callable[..., OutboundGuard]:
    """``no_way_out(*hosts)`` refuses, from then on, every connection but to the loopback and
    to ``hosts``; the guard it returns lists what was refused."""

    def install(*allowed: str) -> OutboundGuard:
        guard = OutboundGuard(LOOPBACK | frozenset(allowed))
        lookup, connect, connect_ex = (
            socket.getaddrinfo,
            socket.socket.connect,
            socket.socket.connect_ex,
        )

        def guarded_lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
            guard.check(host)
            return lookup(host, *args, **kwargs)

        def guarded_connect(self: socket.socket, address: Any) -> None:
            if isinstance(address, tuple):
                guard.check(address[0])
            connect(self, address)

        def guarded_connect_ex(self: socket.socket, address: Any) -> int:
            if isinstance(address, tuple):
                guard.check(address[0])
            return connect_ex(self, address)

        monkeypatch.setattr(socket, "getaddrinfo", guarded_lookup)
        monkeypatch.setattr(socket.socket, "connect", guarded_connect)
        monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
        return guard

    return install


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
