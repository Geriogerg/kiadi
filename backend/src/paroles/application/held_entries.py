# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an import left for a moderator, as the next import finds it (roadmap S35b, ADR-0041).

One item waits per statement: a newer entry replaces the one that waited, which is withdrawn. A
source is shared by the statements of its sitting: a change of it alone waits once, whichever
statement's entry brought it. An entry is the same whenever it was downloaded and whatever
version of its adapter wrote it; one a moderator refused never waits again.

``HeldEntries`` is read once per transaction of the import, which holds its bot's account: no
decision on the bot's items changes them meanwhile.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Self

from paroles.application.contributions import audit_transition
from paroles.application.entry_writer import described
from paroles.domain.contribution import ContributionEvent
from paroles.domain.entities import AppUser, Contribution, Source, Statement
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import Visibility
from paroles.domain.held_entries import HeldEntry, same_entry, same_source
from paroles.domain.ids import SourceId, StatementId
from paroles.ports.repositories import UnitOfWork

REPLACED = "replaced by a newer entry"


async def asks_for_its_source_only(
    uow: UnitOfWork, statement: Statement, entry: EntryV1, source: Source
) -> bool:
    """Whether ``entry`` changes nothing of a statement already decided: only its source."""
    person = await uow.persons.get(statement.person_id)
    return (
        statement.visibility is not Visibility.HIDDEN_PENDING
        and person is not None
        and person.wikidata_qid == entry.person.wikidata_qid
        and described(statement, entry, person, source) == statement
    )


class HeldEntries:
    """The items of ``bot`` that wait, kept up to date as the import adds and replaces them."""

    def __init__(self, bot: AppUser, waiting: Sequence[HeldEntry]) -> None:
        self._bot = bot
        self._waiting = {held.statement_id: held for held in waiting}
        self._of_source: dict[SourceId, set[StatementId]] = {}
        for held in waiting:
            self._of_source.setdefault(held.source_id, set()).add(held.statement_id)
        self._refused: dict[SourceId, Sequence[tuple[StatementId, Contribution]]] = {}

    @classmethod
    async def of(cls, uow: UnitOfWork, bot: AppUser) -> Self:
        return cls(bot, await uow.contributions.held_entries(bot.id))

    def add(self, item: Contribution, statement: Statement) -> None:
        self._waiting[statement.id] = HeldEntry(item.id, statement.id, statement.source_id)
        self._of_source.setdefault(statement.source_id, set()).add(statement.id)

    async def waits(self, uow: UnitOfWork, statement: Statement, entry: EntryV1) -> bool:
        """Whether this very entry of the statement waits already."""
        item = await self._item(uow, self._waiting.get(statement.id))
        return item is not None and same_entry(item.payload, entry.to_json_dict())

    async def source_waits(self, uow: UnitOfWork, source: Source, entry: EntryV1) -> bool:
        """Whether an item, of any statement of the source, already asks for what ``entry``
        says of it."""
        for held in self._in(source):
            item = await self._item(uow, held)
            if item is not None and same_source(item.payload, entry.to_json_dict()):
                return True
        return False

    async def refused(self, uow: UnitOfWork, statement: Statement, entry: EntryV1) -> bool:
        """Whether a moderator refused this very entry of the statement."""
        payload = entry.to_json_dict()
        return any(
            statement_id == statement.id and same_entry(item.payload, payload)
            for statement_id, item in await self._refused_in(uow, statement.source_id)
        )

    async def source_refused(self, uow: UnitOfWork, source: Source, entry: EntryV1) -> bool:
        """Whether a moderator refused what ``entry`` says of the source, asked for alone."""
        payload = entry.to_json_dict()
        for statement_id, item in await self._refused_in(uow, source.id):
            if same_source(item.payload, payload) and await self._source_only(
                uow, statement_id, item, source
            ):
                return True
        return False

    async def replace(self, uow: UnitOfWork, statement: Statement, *, at: datetime) -> None:
        """Withdraw what waited on the statement, if anything did."""
        held = self._waiting.pop(statement.id, None)
        if held is not None:
            self._of_source[held.source_id].discard(statement.id)
        item = await self._item(uow, held)
        if item is None:
            return
        withdrawn = replace(
            item.apply(ContributionEvent.WITHDRAW), decided_at=at, decision_reason=REPLACED
        )
        await uow.contributions.set_status(withdrawn)
        await audit_transition(uow, item, withdrawn, by=self._bot.id)

    async def replace_words(
        self, uow: UnitOfWork, statement: Statement, source: Source, *, at: datetime
    ) -> None:
        """Withdraw what waited on the statement if it asked for other words than its own."""
        item = await self._item(uow, self._waiting.get(statement.id))
        if item is not None and not await self._source_only(uow, statement.id, item, source):
            await self.replace(uow, statement, at=at)

    async def replace_source(self, uow: UnitOfWork, source: Source, *, at: datetime) -> None:
        """Withdraw the items that asked only for another change of the source."""
        for held in self._in(source):
            item = await self._item(uow, held)
            if item is None or not await self._source_only(uow, held.statement_id, item, source):
                continue
            statement = await uow.statements.get(held.statement_id)
            if statement is not None:
                await self.replace(uow, statement, at=at)

    def _in(self, source: Source) -> list[HeldEntry]:
        return [self._waiting[each] for each in sorted(self._of_source.get(source.id, ()))]

    async def _refused_in(
        self, uow: UnitOfWork, source_id: SourceId
    ) -> Sequence[tuple[StatementId, Contribution]]:
        if source_id not in self._refused:
            self._refused[source_id] = await uow.contributions.refused_entries(
                self._bot.id, source_id
            )
        return self._refused[source_id]

    @staticmethod
    async def _item(uow: UnitOfWork, held: HeldEntry | None) -> Contribution | None:
        return None if held is None else await uow.contributions.get(held.contribution_id)

    @staticmethod
    async def _source_only(
        uow: UnitOfWork, statement_id: StatementId, item: Contribution, source: Source
    ) -> bool:
        statement = await uow.statements.get(statement_id)
        return statement is not None and await asks_for_its_source_only(
            uow, statement, EntryV1.model_validate(item.payload), source
        )
