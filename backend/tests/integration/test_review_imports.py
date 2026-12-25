# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the entries of an import that wait (roadmap S35b, ADR-0041).

Held by the import itself, for a fictional publisher the registry does not know. As the
application role; synthetic words of a fictional person.
"""

import asyncio
from collections.abc import Iterable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.entry_writer import EntryWriter
from paroles.application.import_statements import ImportStatements
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.review_imports import ImportSheet, ReviewImports
from paroles.domain.entities import AppUser, Contribution, Statement
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import (
    Attestation,
    ContributionKind,
    ContributionStatus,
    ModerationActionKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import (
    AttestationMissingError,
    ChangedSincePreviewError,
    InvalidTransition,
    InvariantViolationError,
    ModerationRefusedError,
    NotApprovableError,
    NotFoundError,
)
from paroles.domain.held_entries import HeldFor, HeldKind
from paroles.domain.ids import ContributionId, UserId, uuid7
from paroles.ports.repositories import ChangeContext

from .test_import_statements import NOW, PUBLISHERS, UNKNOWN, entry, importer, numbered

__all__ = ["importer"]  # the fixture

pytestmark = pytest.mark.integration

REASONS = {"facts": "Faits inventés pour le test.", "ground": "Fondement inventé pour le test."}
BOTH = frozenset(Attestation)
TITLE = "Compte rendu de la séance n° 42"


class Desk:
    def __init__(
        self, importer: ImportStatements, sessions: async_sessionmaker[AsyncSession]
    ) -> None:
        self.importer = importer
        self.sessions = sessions
        self.moderator = AppUser(
            id=UserId(uuid7()),
            kind=UserKind.ADMIN,
            handle="modo-exemple",
            created_at=NOW,
            roles=("moderator",),
        )
        self.service = ReviewImports(
            self.uow,
            writer=EntryWriter(publishers=PUBLISHERS),
            clock=lambda: NOW + timedelta(days=1),
        )

    def uow(self) -> SqlUnitOfWork:
        return SqlUnitOfWork(self.sessions)

    async def imports(self, *entries: EntryV1) -> None:
        await self.importer.run(numbered(*entries), contributor_handle="bot:an")

    async def waiting(self) -> list[ContributionId]:
        queue = await self.service.queue(self.moderator, cursor=None)
        return [item.contribution.id for item in queue.items]

    async def only(self) -> ImportSheet:
        [item] = await self.waiting()
        return await self.service.sheet(self.moderator, item)

    async def approve(
        self, sheet: ImportSheet, *, attests: Iterable[Attestation] = BOTH
    ) -> Statement:
        decided = await self.service.approve(
            self.moderator,
            sheet.contribution.id,
            seen=sheet.seen,
            attestations=frozenset(attests),
            **REASONS,
        )
        assert decided.contribution.status is ContributionStatus.PUBLISHED
        return await self.statement(sheet)

    async def statement(self, sheet: ImportSheet) -> Statement:
        async with self.uow() as uow:
            found = await uow.statements.get(sheet.asked.statement.id)
        assert found is not None
        return found

    async def rows(self, sql: str, **values: object) -> list[tuple[Any, ...]]:
        async with self.sessions() as session:
            return [tuple(row) for row in await session.execute(text(sql), values)]


@pytest.fixture
async def desk(
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
) -> Desk:
    made = Desk(importer, session_factory)
    async with made.uow() as uow:
        await uow.users.add(made.moderator)
        await uow.commit()
    return made


def record(number: int, **overrides: Any) -> EntryV1:
    return entry(
        text=f"Prise de parole inventée n° {number}.",
        provenance={"source_record_id": str(number)},
        **overrides,
    )


# --- 9 and 10: what waits, and an item --------------------------------------------------------


async def test_the_queue_lists_the_entries_that_wait_oldest_first_page_by_page(desk: Desk) -> None:
    await desk.imports(record(0))  # official: published, never listed
    for number in (1, 2, 3):
        await desk.imports(record(number, source=UNKNOWN | {"external_id": f"CR-{number}"}))

    first = await desk.service.queue(desk.moderator, cursor=None, limit=2)
    rest = await desk.service.queue(desk.moderator, cursor=first.next_cursor, limit=2)

    items = [*first.items, *rest.items]
    assert [item.entry.text for item in items] == [
        f"Prise de parole inventée n° {number}." for number in (1, 2, 3)
    ]
    assert rest.next_cursor is None
    assert {(item.kind, item.held_for, item.bot_handle) for item in items} == {
        (HeldKind.NEW_STATEMENT, HeldFor.PUBLISHER_UNKNOWN, "bot:an")
    }
    assert items[0].person.display_name == "Personne Exemple"


async def test_a_contribution_of_a_person_is_not_an_entry_of_an_import(desk: Desk) -> None:
    person = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.HUMAN,
        handle="lea-exemple",
        created_at=NOW,
    )
    held = Contribution(
        id=ContributionId(uuid7()),
        contributor_id=person.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload=entry(source=UNKNOWN).to_json_dict(),
        created_at=NOW,
        status=ContributionStatus.AWAITING_REVIEW,
    )
    async with desk.uow() as uow:
        await uow.users.add(person)
        await uow.contributions.add(held)
        await uow.commit()

    assert await desk.waiting() == []
    with pytest.raises(NotFoundError):
        await desk.service.sheet(desk.moderator, held.id)
    with pytest.raises(NotFoundError):
        await desk.service.reject(desk.moderator, held.id, **REASONS)


async def test_an_item_shows_what_it_changes_and_who_shares_its_source(desk: Desk) -> None:
    await desk.imports(record(1), record(2), record(3))
    await desk.imports(record(1, source=UNKNOWN | {"title": "Titre à relire"}))

    sheet = await desk.only()

    assert (sheet.asked.kind, sheet.held_for) == (
        HeldKind.SOURCE_CHANGE,
        HeldFor.PUBLISHER_UNKNOWN,
    )
    assert sheet.asked.changed == ("source_title", "source_publisher")
    assert (sheet.asked.source.title, sheet.asked.wanted_source.title) == (TITLE, "Titre à relire")
    assert (sheet.publisher, sheet.wanted_publisher) == ("Éditeur Exemple", None)
    assert sheet.shared_by == 3  # the public statements that show this source
    assert (sheet.refusal, sheet.needs, sheet.decisions) == (None, frozenset(), ())


# --- 11 to 13: an approval --------------------------------------------------------------------


async def test_an_approved_statement_is_public_and_checked_by_a_person(desk: Desk) -> None:
    await desk.imports(entry(source=UNKNOWN))
    sheet = await desk.only()

    statement = await desk.approve(sheet)

    assert (statement.visibility, statement.verification_level) == (
        Visibility.PUBLIC,
        VerificationLevel.HUMAN_VERIFIED,
    )
    assert await desk.waiting() == []
    passages = await desk.rows("SELECT visibility, is_searchable FROM passage")
    assert set(passages) == {("public", True)}
    assert await desk.rows(
        "SELECT target_type, target_id, action, facts_and_circumstances, sent_to_author,"
        " cardinality(attestations) FROM moderation_action"
    ) == [("contribution", sheet.contribution.id, "approve", REASONS["facts"], False, 2)]
    assert ("moderation.approve",) in await desk.rows("SELECT action FROM audit_event")
    assert await desk.rows(
        "SELECT reason FROM revision WHERE entity_type = 'statement' ORDER BY revision DESC LIMIT 1"
    ) == [("approved by the moderation",)]


@pytest.mark.parametrize("hidden", [False, True])
async def test_an_approved_correction_is_applied_and_a_hidden_statement_stays_hidden(
    desk: Desk,
    hidden: bool,  # noqa: FBT001 (a parameter of the test)
) -> None:
    await desk.imports(entry())
    [(statement_id,)] = await desk.rows("SELECT id FROM statement")
    if hidden:
        await ModerateStatement(desk.uow).decide(
            desk.moderator, statement_id, ModerationActionKind.HIDE, **REASONS
        )
    await desk.imports(
        entry(text="Texte corrigé à la source.", source=UNKNOWN | {"title": "Titre corrigé"})
    )
    sheet = await desk.only()
    assert sheet.asked.kind is HeldKind.CORRECTION

    statement = await desk.approve(sheet)

    assert statement.text == "Texte corrigé à la source."
    assert statement.verification_level is VerificationLevel.HUMAN_VERIFIED
    assert statement.visibility is (Visibility.HIDDEN_MODERATED if hidden else Visibility.PUBLIC)
    assert statement.current_revision == sheet.asked.statement.current_revision + 1
    assert await desk.rows("SELECT title FROM source") == [("Titre corrigé",)]
    assert await desk.rows("SELECT text FROM passage") == [("Texte corrigé à la source.",)]


async def test_an_approved_change_of_a_source_leaves_its_statements_as_they_are(
    desk: Desk,
) -> None:
    await desk.imports(record(1), record(2))
    await desk.imports(record(1, source=UNKNOWN | {"title": "Titre corrigé"}))
    sheet = await desk.only()

    statement = await desk.approve(sheet, attests=())

    assert statement == sheet.asked.statement
    assert await desk.rows("SELECT title FROM source") == [("Titre corrigé",)]
    # The other statement's entry asks for nothing more.
    await desk.imports(record(2, source=UNKNOWN | {"title": "Titre corrigé"}))
    assert await desk.waiting() == []


# An approval is final for the next import too: the same entry changes nothing.
async def test_an_approved_entry_imported_again_changes_nothing(desk: Desk) -> None:
    await desk.imports(entry(source=UNKNOWN))
    approved = await desk.approve(await desk.only())

    report = await desk.importer.run(numbered(entry(source=UNKNOWN)), contributor_handle="bot:an")

    assert report.unchanged == 1
    [(level, visibility)] = await desk.rows("SELECT verification_level, visibility FROM statement")
    assert (level, visibility) == (approved.verification_level, approved.visibility)


# --- 14: what an approval refuses -------------------------------------------------------------


@pytest.mark.parametrize("attests", [(), (Attestation.READ_AT_SOURCE,)])
async def test_words_are_approved_only_once_attested(
    desk: Desk, attests: tuple[Attestation, ...]
) -> None:
    await desk.imports(entry(source=UNKNOWN))
    sheet = await desk.only()

    with pytest.raises(AttestationMissingError):
        await desk.approve(sheet, attests=attests)

    assert await desk.statement(sheet) == sheet.asked.statement
    assert await desk.waiting() == [sheet.contribution.id]


@pytest.mark.parametrize("changed", ["statement", "source"])
async def test_an_approval_refuses_what_changed_since_it_was_read(desk: Desk, changed: str) -> None:
    await desk.imports(entry())
    await desk.imports(entry(text="Texte corrigé à la source.", source=UNKNOWN))
    sheet = await desk.only()
    if changed == "statement":
        await ModerateStatement(desk.uow).decide(
            desk.moderator, sheet.asked.statement.id, ModerationActionKind.HIDE, **REASONS
        )
    else:
        await desk.imports(record(9, source={"title": "Titre d'un import plus récent"}))

    with pytest.raises(ChangedSincePreviewError):
        await desk.approve(sheet)

    assert (await desk.statement(sheet)).text == entry().text


async def test_words_removed_for_a_legal_reason_are_never_approved(desk: Desk) -> None:
    await desk.imports(entry(), record(2, source=UNKNOWN | {"external_id": "CR-2"}))
    waiting = await desk.only()
    # The same words as those waiting, elsewhere, removed since they were held.
    async with desk.uow() as uow:
        bot = await uow.users.get_by_handle("bot:an")
        [public] = await uow.statements.list_public_for_person(waiting.asked.statement.person_id)
        assert bot is not None
        context = ChangeContext(author_id=bot.id, reason="test")
        await uow.statements.update(replace(public, text=waiting.asked.wanted.text), context)
        await uow.commit()
    await ModerateStatement(desk.uow).decide(
        desk.moderator, public.id, ModerationActionKind.REMOVE_LEGAL, **REASONS
    )

    sheet = await desk.only()
    assert sheet.refusal == "removed_legal"
    with pytest.raises(NotApprovableError, match="removed_legal"):
        await desk.approve(sheet)

    assert (await desk.statement(sheet)).visibility is Visibility.HIDDEN_PENDING


# Review of S35b: others show the source; its change says nothing of the words removed.
async def test_a_change_of_a_source_is_approved_though_its_statement_was_removed(
    desk: Desk,
) -> None:
    await desk.imports(record(1), record(2))
    await desk.imports(record(1, source=UNKNOWN | {"title": "Titre corrigé"}))
    [item] = await desk.waiting()
    before = await desk.service.sheet(desk.moderator, item)
    await ModerateStatement(desk.uow).decide(
        desk.moderator, before.asked.statement.id, ModerationActionKind.REMOVE_LEGAL, **REASONS
    )

    statement = await desk.approve(await desk.only(), attests=())

    assert statement.visibility is Visibility.REMOVED_LEGAL
    assert await desk.rows("SELECT title FROM source") == [("Titre corrigé",)]


# --- 15 and 16: a refusal, and who decides ----------------------------------------------------


async def test_a_refused_statement_is_never_public_and_does_not_come_back(desk: Desk) -> None:
    await desk.imports(entry(source=UNKNOWN))
    sheet = await desk.only()

    decided = await desk.service.reject(desk.moderator, sheet.contribution.id, **REASONS)

    assert decided.contribution.status is ContributionStatus.REJECTED
    statement = await desk.statement(sheet)
    assert (statement.visibility, statement.verification_level) == (
        Visibility.HIDDEN_PENDING,
        VerificationLevel.REJECTED,
    )
    again = await desk.importer.run(numbered(entry(source=UNKNOWN)), contributor_handle="bot:an")
    assert (again.withheld, await desk.waiting()) == (1, [])
    # Other words of the same record come back to a moderator, who may approve them.
    await desk.imports(entry(text="Texte corrigé à la source."))
    newer = await desk.only()
    assert (newer.asked.kind, newer.held_for) == (HeldKind.NEW_STATEMENT, HeldFor.REFUSED_BEFORE)
    assert (await desk.approve(newer)).visibility is Visibility.PUBLIC


async def test_a_refused_correction_leaves_the_statement_as_it_is(desk: Desk) -> None:
    await desk.imports(entry())
    await desk.imports(entry(text="Texte à refuser.", source=UNKNOWN | {"title": "Autre"}))
    sheet = await desk.only()

    await desk.service.reject(desk.moderator, sheet.contribution.id, **REASONS)

    assert await desk.statement(sheet) == sheet.asked.statement
    assert await desk.rows("SELECT title FROM source") == [(TITLE,)]
    assert await desk.waiting() == []


async def test_only_a_moderator_reads_and_decides(desk: Desk) -> None:
    await desk.imports(entry(source=UNKNOWN))
    sheet = await desk.only()
    async with desk.sessions() as session, session.begin():
        await session.execute(text("UPDATE app_user SET roles = '{}' WHERE kind = 'admin'"))

    with pytest.raises(ModerationRefusedError):
        await desk.waiting()
    with pytest.raises(ModerationRefusedError):
        await desk.service.sheet(desk.moderator, sheet.contribution.id)
    with pytest.raises(ModerationRefusedError):
        await desk.approve(sheet)
    with pytest.raises(ModerationRefusedError):
        await desk.service.reject(desk.moderator, sheet.contribution.id, **REASONS)


async def test_an_item_is_decided_once_with_both_reasons(desk: Desk) -> None:
    await desk.imports(entry(source=UNKNOWN))
    sheet = await desk.only()
    with pytest.raises(InvariantViolationError):
        await desk.service.reject(
            desk.moderator, sheet.contribution.id, facts=" ", ground=REASONS["ground"]
        )

    decisions = await asyncio.gather(
        desk.approve(sheet),
        desk.service.reject(desk.moderator, sheet.contribution.id, **REASONS),
        return_exceptions=True,
    )

    assert sum(isinstance(each, InvalidTransition) for each in decisions) == 1
    assert await desk.rows("SELECT count(*) FROM moderation_action") == [(1,)]
    decided = await desk.service.sheet(desk.moderator, sheet.contribution.id)
    assert len(decided.decisions) == 1  # still read once decided, with its decision
