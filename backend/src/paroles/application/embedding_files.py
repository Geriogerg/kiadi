# SPDX-License-Identifier: AGPL-3.0-or-later
"""Embedding through files, on a machine with a GPU (roadmap S07, docs/ops/gpu-batch.md).

The server exports the public passages that have no vector; the GPU machine embeds them
(``embed_texts``); the server imports the vectors, under the same rule as ``EmbedPassages``:
the vector index holds one model.
"""

from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import batched

from paroles.application.embed_passages import use_model
from paroles.domain.ids import PassageId
from paroles.ports.repositories import UnitOfWork
from paroles.ports.search import Vector


async def texts_to_embed(
    uow_factory: Callable[[], UnitOfWork], *, page_size: int = 1000
) -> AsyncIterator[Sequence[tuple[PassageId, str]]]:
    """Pages of (ID, text) of the public passages without a vector; hidden text never leaves."""
    after: PassageId | None = None
    while True:
        async with uow_factory() as uow:
            page = await uow.vector_index.missing(after=after, limit=page_size)
        if not page:
            return
        yield page
        after = page[-1][0]


@dataclass(slots=True)
class ImportVectorsReport:
    stored: int = 0
    # Unknown passages (cut again since the export), no longer public, or already embedded.
    skipped: int = 0
    replaced_model: str | None = None


class ImportVectors:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], *, batch_size: int = 500) -> None:
        self._uow_factory = uow_factory
        self._batch_size = batch_size

    async def run(
        self,
        model_id: str,
        vectors: Iterable[tuple[PassageId, Vector]],
        *,
        dimensions: int,
        replace: bool = False,
    ) -> ImportVectorsReport:
        """Store the vectors of ``model_id``, one transaction a batch.

        Raises:
            ConfigurationError: If the vectors are not the size of the index's.
            ConflictError: If the index holds vectors of another model and ``replace`` is false,
                or if it was replaced meanwhile.
        """
        replaced = await use_model(
            self._uow_factory,
            model_id,
            dimensions,
            replace=replace,
            action=f"importing vectors of {model_id}",
        )
        report = ImportVectorsReport(replaced_model=replaced)
        for batch in batched(vectors, self._batch_size, strict=False):
            async with self._uow_factory() as uow:
                stored = await uow.vector_index.store(model_id, dict(batch))
                await uow.commit()
            report.stored += stored
            report.skipped += len(batch) - stored
        return report
