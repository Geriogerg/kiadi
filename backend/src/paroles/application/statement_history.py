# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public history of one statement: each version, its author, its reason and what it
changed (roadmap S13, ADR-0024).

Only a statement that has a page has a public history: public, of an active person. The first
version is the creation; every later one is compared with the version before it, on the fields
a reader sees (``domain/revisions.py``).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from paroles.domain.entities import AppUser
from paroles.domain.errors import NotFoundError
from paroles.domain.ids import StatementId, UserId
from paroles.domain.revisions import Revision, StatementChanges, statement_changes
from paroles.ports.repositories import UnitOfWork


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """``changes`` is None for the first version: it created the statement."""

    revision: Revision
    author: AppUser
    changes: StatementChanges | None


class GetStatementHistory:
    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def run(self, statement_id: StatementId) -> Sequence[HistoryEntry] | None:
        """The versions of a public statement of an active person, newest first, else None."""
        async with self._uow_factory() as uow:
            if await uow.statements.get_public(statement_id) is None:
                return None
            revisions = await uow.statements.revisions(statement_id)
            authors: dict[UserId, AppUser] = {}
            for revision in revisions:
                if revision.author_id not in authors:
                    author = await uow.users.get(revision.author_id)
                    if author is None:  # a foreign key guarantees it
                        raise NotFoundError("the author of a stored revision is missing")
                    authors[revision.author_id] = author
        changes: list[StatementChanges | None] = [None]
        changes.extend(statement_changes(old.data, new.data) for old, new in pairwise(revisions))
        return [
            HistoryEntry(revision, authors[revision.author_id], changed)
            for revision, changed in reversed(list(zip(revisions, changes, strict=True)))
        ]
