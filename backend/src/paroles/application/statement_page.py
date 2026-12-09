# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page of one statement: its words, passages, source and context (roadmap S06).

Only a public statement of an active person has a page. The context is the passages just
before and after it in the same source, taken from the neighbouring statements that the default
search may show (searchable, person active), in the order of the source (``start_ms``). A
statement without ``start_ms`` has no context: its place in the source is unknown. Neighbours
are the previous and next *indexed* statements: the chair and speakers outside the registry are
not imported.

The page also holds the published replies to the statement (right of reply, roadmap S15).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from paroles.domain.entities import (
    AppUser,
    Passage,
    Person,
    Publisher,
    Source,
    SourceArchive,
    Statement,
)
from paroles.domain.errors import NotFoundError
from paroles.domain.ids import PersonId, StatementId
from paroles.domain.moderation import PublishedReply
from paroles.ports.repositories import UnitOfWork

CONTEXT_PASSAGES = 2


@dataclass(frozen=True, slots=True)
class ContextPassage:
    passage: Passage
    person: Person


@dataclass(frozen=True, slots=True, kw_only=True)
class StatementPage:
    statement: Statement
    person: Person
    source: Source
    passages: Sequence[Passage]
    publisher: Publisher | None = None
    contributor: AppUser | None = None
    archives: Sequence[SourceArchive] = ()
    before: Sequence[ContextPassage] = ()
    after: Sequence[ContextPassage] = ()
    # The published replies of the person (right of reply), oldest first: shown next to the
    # statement, never as words of the source.
    replies: Sequence[PublishedReply] = ()


class GetStatementPage:
    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def run(self, statement_id: StatementId) -> StatementPage | None:
        """The page of a public statement of an active person, else None."""
        async with self._uow_factory() as uow:
            statement = await uow.statements.get_public(statement_id)
            if statement is None:
                return None
            source = _found(await uow.sources.get(statement.source_id), "source")
            persons: dict[PersonId, Person] = {}

            async def person(person_id: PersonId) -> Person:
                if person_id not in persons:
                    persons[person_id] = _found(await uow.persons.get(person_id), "person")
                return persons[person_id]

            before, after = await uow.passages.context_of(statement, count=CONTEXT_PASSAGES)
            return StatementPage(
                statement=statement,
                person=await person(statement.person_id),
                source=source,
                passages=await uow.passages.list_for_statement(statement.id),
                publisher=(
                    None
                    if source.publisher_id is None
                    else await uow.publishers.get(source.publisher_id)
                ),
                contributor=(
                    None
                    if statement.contributor_id is None
                    else await uow.users.get(statement.contributor_id)
                ),
                archives=await uow.sources.archives(source.id),
                before=[ContextPassage(p, await person(p.person_id)) for p in before],
                after=[ContextPassage(p, await person(p.person_id)) for p in after],
                replies=await uow.replies.published_for(statement.id),
            )


def _found[T](value: T | None, what: str) -> T:
    """A row a foreign key guarantees."""
    if value is None:
        raise NotFoundError(f"the {what} of a stored statement is missing")
    return value
