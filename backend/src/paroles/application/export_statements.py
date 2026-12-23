# SPDX-License-Identifier: AGPL-3.0-or-later
"""Export of public statements in the entry format ``paroles.statement/1``.

docs/11-format-entree.md §11.7: importing an export into an empty database gives the same data
back. What the database holds (text, date, locator, source) comes from the database; how the
person was identified and where the entry came from (attribution, provenance) come from the
contribution that wrote the statement as it is now.
"""

from collections.abc import Callable
from typing import Any

from paroles.domain.entities import Statement
from paroles.domain.entry_format import FORMAT_V1, EntryV1, stored_entry
from paroles.domain.errors import NotFoundError
from paroles.domain.ids import StatementId
from paroles.ports.repositories import UnitOfWork


def _without_none(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


class ExportStatements:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], *, batch_size: int = 200) -> None:
        self._uow_factory = uow_factory
        self._batch_size = batch_size

    async def run(self, write: Callable[[dict[str, Any]], None]) -> int:
        """Write every public statement as one entry; return how many were written."""
        count, after = 0, None
        while True:
            async with self._uow_factory() as uow:
                page = await uow.statements.list_public(after=after, limit=self._batch_size)
                for statement in page:
                    write((await self._entry(uow, statement)).to_json_dict())
            if not page:
                return count
            count += len(page)
            after = StatementId(page[-1].id)

    @staticmethod
    async def _entry(uow: UnitOfWork, statement: Statement) -> EntryV1:
        person = await uow.persons.get(statement.person_id)
        source = await uow.sources.get(statement.source_id)
        contribution = await uow.contributions.current_for_statement(
            statement.id, statement.contribution_id
        )
        if person is None or source is None or contribution is None:
            raise NotFoundError(f"statement {statement.id} lacks its person, source or origin")
        publisher = (
            None if source.publisher_id is None else await uow.publishers.get(source.publisher_id)
        )
        written: dict[str, Any] = dict(contribution.payload)
        written_source: dict[str, Any] = dict(written.get("source", {}))
        locator = _without_none(
            {
                "char_start": statement.char_start,
                "char_end": statement.char_end,
                "start_ms": statement.start_ms,
                "end_ms": statement.end_ms,
            }
        )
        data = _without_none(
            {
                "format": FORMAT_V1,
                "person": {"wikidata_qid": person.wikidata_qid},
                "text": statement.text,
                "language": statement.language,
                "spoken_at": statement.spoken_display(),
                "source": _without_none(
                    {
                        "url": source.canonical_url,
                        "kind": source.kind.value,
                        "external_id": source.external_id,
                        "title": source.title,
                        "published_at": source.published_display(),
                        "publisher_domain": (
                            publisher.domain
                            if publisher is not None
                            else written_source.get("publisher_domain")
                        ),
                        "license": source.license,
                    }
                ),
                "locator": locator or None,
                "attribution": written.get("attribution"),
                "provenance": written.get("provenance"),
            }
        )
        # A statement the site published passed the longest text of its day.
        return stored_entry(data)
