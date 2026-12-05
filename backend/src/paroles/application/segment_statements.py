# SPDX-License-Identifier: AGPL-3.0-or-later
"""Catch-up segmentation: cut into passages the statements that lack current ones (S06).

The import cuts the statements it writes. This use case is for the others: statements stored
before segmentation existed, and passages cut by older rules (``SEGMENTER_VERSION``). It runs
by hand (``paroles segment``), in batches, one transaction per batch; run again, it continues.
"""

from collections.abc import Callable
from dataclasses import dataclass

from paroles.domain.errors import NotFoundError
from paroles.domain.ids import StatementId
from paroles.domain.segmentation import SEGMENTER_VERSION, segment_statement
from paroles.ports.repositories import UnitOfWork


@dataclass(slots=True)
class SegmentReport:
    statements: int = 0
    passages: int = 0


class SegmentStatements:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], *, batch_size: int = 200) -> None:
        self._uow_factory = uow_factory
        self._batch_size = batch_size

    async def run(self) -> SegmentReport:
        report = SegmentReport()
        after: StatementId | None = None
        while True:
            async with self._uow_factory() as uow:
                ids = await uow.passages.statements_to_segment(
                    SEGMENTER_VERSION, after=after, limit=self._batch_size
                )
                if not ids:
                    return report
                for statement_id in ids:
                    # Locked before it is cut: an import cannot revise it until the commit.
                    statement = await uow.statements.lock(statement_id)
                    if statement is None:  # listed in this same transaction
                        raise NotFoundError(f"statement {statement_id} does not exist")
                    passages = segment_statement(statement)
                    if await uow.passages.replace_for_statement(statement_id, passages):
                        report.statements += 1
                        report.passages += len(passages)
                await uow.commit()
            after = ids[-1]
