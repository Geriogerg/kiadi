# SPDX-License-Identifier: AGPL-3.0-or-later
"""Traces of the exchanges with an LLM (roadmap S16, ADR-0028)."""

from dataclasses import dataclass
from typing import Protocol

from paroles.domain.stance import LlmUsage


@dataclass(frozen=True, slots=True)
class LlmCall:
    """One exchange with an LLM, as it is traced: which system, what it cost and how it ended.
    Never what it read nor what it wrote: no hypothesis, no passage, no answer."""

    name: str
    engine: str
    model: str
    prompt_version: str
    usage: LlmUsage
    # "ok", or why there is no answer: a refusal code, "unreachable", "refused".
    outcome: str


class LlmTracer(Protocol):
    def record(self, call: LlmCall) -> None:
        """Keep the call for the trace store. Never raises and never waits for the network:
        a trace is not worth a search."""
        ...

    async def aclose(self) -> None:
        """Send what is kept, for a short time at most. Closing twice is harmless."""
        ...
