# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes by similarity to centroids (roadmap S14, docs/03-architecture.md §3.3.6).

Each theme has a centroid: the mean direction of the vectors of its definition and of its
examples, embedded as documents by the model of the passages' vectors. A passage is compared
to every centroid (cosine); the threshold and the margin sort the themes. The model is used
once, for the definitions: the passages come with their stored vectors.
"""

import threading
from collections.abc import Sequence

from paroles.domain.errors import ConfigurationError
from paroles.domain.topics import Decision, Taxonomy, centroid, decide, similarity
from paroles.ports.search import Embedder
from paroles.ports.topics import TopicInput


class CentroidTopicAssigner:
    """Args:
    embedder: The model of the passages' vectors; it embeds the taxonomy on first use.
    taxonomy: The themes.
    threshold: The cosine from which a passage has a theme.
    margin: Around the threshold, a theme is left uncertain (for an arbiter); 0 for none.

    Raises:
        ConfigurationError: If the taxonomy holds no topic.
    """

    def __init__(
        self, embedder: Embedder, taxonomy: Taxonomy, *, threshold: float, margin: float = 0.0
    ) -> None:
        if not taxonomy.topics:
            raise ConfigurationError("the taxonomy holds no topic: nothing can be assigned")
        self._embedder = embedder
        self._taxonomy = taxonomy
        self._threshold = threshold
        self._margin = margin
        self._lock = threading.Lock()
        self._centroids: dict[str, list[float]] | None = None

    @property
    def taxonomy(self) -> Taxonomy:
        return self._taxonomy

    @property
    def embedding_model(self) -> str:
        return self._embedder.model_id

    @property
    def threshold(self) -> float:
        return self._threshold

    @property
    def margin(self) -> float:
        return self._margin

    def _load(self) -> dict[str, list[float]]:
        with self._lock:
            if self._centroids is None:
                texts = [
                    (topic.slug, text)
                    for topic in self._taxonomy.topics
                    for text in (topic.definition_fr, *topic.examples)
                ]
                vectors = self._embedder.embed_documents([text for _, text in texts])
                by_slug: dict[str, list[Sequence[float]]] = {}
                for (slug, _), vector in zip(texts, vectors, strict=True):
                    by_slug.setdefault(slug, []).append(vector)
                self._centroids = {slug: centroid(group) for slug, group in by_slug.items()}
            return self._centroids

    def assign(self, passages: Sequence[TopicInput]) -> list[Decision]:
        if not passages:
            return []
        centroids = self._load()
        dimensions = self._embedder.dimensions
        decisions: list[Decision] = []
        for passage in passages:
            if len(passage.vector) != dimensions:
                raise ConfigurationError(
                    f"a passage vector has {len(passage.vector)} dimensions; "
                    f"{self.embedding_model} gives {dimensions}"
                )
            scores = {slug: similarity(passage.vector, mean) for slug, mean in centroids.items()}
            decisions.append(decide(scores, threshold=self._threshold, margin=self._margin))
        return decisions
