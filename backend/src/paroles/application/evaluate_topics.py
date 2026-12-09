# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure a system of themes on annotated passages (roadmap S14, docs/07-evaluation.md).

The passages are embedded here, from their text: the evaluation needs no database. With an
arbiter, every call is paid; the run accounts for its cost (not in the ledger, like the other
evaluations).
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from paroles.application.label_topics import LabelTopics
from paroles.domain.eval_topics import TopicItem
from paroles.ports.search import Embedder
from paroles.ports.topics import TopicInput


@dataclass(slots=True)
class TopicsRun:
    predicted: dict[UUID, frozenset[str]] = field(default_factory=dict)
    arbitrated: int = 0
    errors: int = 0
    cost_eur: float = 0.0


class EvaluateTopics:
    def __init__(self, embedder: Embedder, labelling: LabelTopics) -> None:
        self._embedder = embedder
        self._labelling = labelling

    async def run(self, items: Sequence[TopicItem]) -> TopicsRun:
        """The themes the system gives each passage.

        Raises:
            ConfigurationError: If the arbiter cannot answer anyone (a refused key).
        """
        run = TopicsRun()
        texts = [item.text for item in items]
        vectors = await asyncio.to_thread(self._embedder.embed_documents, texts)
        inputs = [TopicInput(text, vector) for text, vector in zip(texts, vectors, strict=True)]
        decisions = await asyncio.to_thread(self._labelling.decide, inputs)
        for item, decision in zip(items, decisions, strict=True):
            settled = await self._labelling.settle(item.text, decision)
            if settled.usage is not None:
                run.arbitrated += 1
                run.errors += settled.error is not None
                run.cost_eur += settled.usage.cost_eur
            run.predicted[item.passage_id] = frozenset(label.slug for label in settled.labels)
        return run
