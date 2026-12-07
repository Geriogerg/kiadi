# SPDX-License-Identifier: AGPL-3.0-or-later
"""Embed texts read from a file, without the database (roadmap S07, docs/ops/gpu-batch.md)."""

from collections.abc import Container, Iterable, Iterator

from paroles.domain.ids import PassageId
from paroles.ports.search import Embedder, Vector


def embed_texts(
    embedder: Embedder,
    texts: Iterable[tuple[PassageId, str]],
    *,
    skip: Container[PassageId],
    batch_size: int,
) -> Iterator[list[tuple[PassageId, Vector]]]:
    """Batches of (ID, vector), in the order of ``texts``, for the IDs not in ``skip``."""
    batch: list[tuple[PassageId, str]] = []
    for passage_id, text in texts:
        if passage_id in skip:
            continue
        batch.append((passage_id, text))
        if len(batch) == batch_size:
            yield _embed(embedder, batch)
            batch = []
    if batch:
        yield _embed(embedder, batch)


def _embed(
    embedder: Embedder, batch: list[tuple[PassageId, str]]
) -> list[tuple[PassageId, Vector]]:
    vectors = embedder.embed_documents([text for _, text in batch])
    return [(passage_id, vector) for (passage_id, _), vector in zip(batch, vectors, strict=True)]
