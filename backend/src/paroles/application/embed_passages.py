# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vectors of passages (roadmap S07): embed the public passages that have none.

Runs by hand (``paroles index embed``), in batches. The vector index holds one model: its
vectors all come from it (foreign key, migration 0012).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from paroles.domain.errors import ConfigurationError, ConflictError
from paroles.domain.ids import PassageId
from paroles.ports.repositories import UnitOfWork
from paroles.ports.search import Embedder


@dataclass(slots=True)
class EmbedReport:
    passages: int = 0
    # The model whose vectors were cleared to make room for this one, if any.
    replaced_model: str | None = None


class EmbedPassages:
    def __init__(
        self, uow_factory: Callable[[], UnitOfWork], embedder: Embedder, *, batch_size: int = 64
    ) -> None:
        self._uow_factory = uow_factory
        self._embedder = embedder
        self._batch_size = batch_size

    async def run(self, *, replace: bool = False) -> EmbedReport:
        """Embed batch after batch, one transaction each; run again, it continues.

        Args:
            replace: If the index holds vectors of another model, clear them all and make this
                embedder's model the model of the index (recorded in the audit log).

        Raises:
            ConfigurationError: If the embedder's vectors are not the size of the index's.
            ConflictError: If the index holds vectors of another model and ``replace`` is false.
        """
        model_id = self._embedder.model_id
        replaced = await use_model(
            self._uow_factory,
            model_id,
            self._embedder.dimensions,
            replace=replace,
            action=f"embedding with {model_id}",
        )
        report = EmbedReport(replaced_model=replaced)
        after: PassageId | None = None
        while True:
            async with self._uow_factory() as uow:
                batch = await uow.vector_index.missing(after=after, limit=self._batch_size)
            if not batch:
                return report
            # Outside any transaction: the model may take seconds on a CPU.
            vectors = await asyncio.to_thread(
                self._embedder.embed_documents, [passage_text for _, passage_text in batch]
            )
            ids = [passage_id for passage_id, _ in batch]
            async with self._uow_factory() as uow:
                report.passages += await uow.vector_index.store(
                    model_id, dict(zip(ids, vectors, strict=True))
                )
                await uow.commit()
            after = batch[-1][0]


async def use_model(
    uow_factory: Callable[[], UnitOfWork],
    model_id: str,
    dimensions: int,
    *,
    replace: bool,
    action: str,
) -> str | None:
    """Make ``model_id`` the model of the vector index; return the model it replaced, if any.

    Args:
        action: What needs the model, for the error message ("embedding with <model>").

    Raises:
        ConfigurationError: If the model's vectors are not the size of the index's.
        ConflictError: If the index holds vectors of another model and ``replace`` is false.
    """
    async with uow_factory() as uow:
        if dimensions != uow.vector_index.dimensions:
            raise ConfigurationError(
                f"{model_id} gives vectors of {dimensions} dimensions; the vector index holds "
                f"vectors of {uow.vector_index.dimensions}"
            )
        # Locked until the commit: what is decided here is what is stored and audited.
        current = await uow.vector_index.claim_model(model_id)
        if current == model_id:
            return None
        if current is not None and not replace:
            raise ConflictError(
                f"the vector index holds vectors of {current}; {action} needs --replace, which "
                "clears every vector first"
            )
        if current is not None:
            await uow.vector_index.replace_model(model_id)
        await uow.audit.record(
            "vector_index.model_set" if current is None else "vector_index.model_replaced",
            target_type="embedding_index",
            details={"from": current, "to": model_id},
        )
        await uow.commit()
        return current
