# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import of entries paroles.statement/1 (docs/11-format-entree.md §11.4, §11.5).

Synthetic data only: a fictional person and a fictional publisher.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.models import (
    ContributionRow,
    PassageRow,
    RevisionRow,
    StatementRow,
    VerificationCheckRow,
)
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.entry_writer import EntryWriter
from paroles.application.export_statements import ExportStatements
from paroles.application.import_statements import ImportStatements
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.seed import seed_bot_users
from paroles.domain.contribution import PublicationDecision
from paroles.domain.entities import AppUser, Contribution, Person
from paroles.domain.entry_format import FORMAT_V1, EntryV1
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    ModerationActionKind,
    PersonKind,
    PersonStatus,
    PublisherKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import DomainError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.registry import RegistryPublisher
from paroles.domain.segmentation import SEGMENTER_VERSION, passage_spans
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
QID = "Q123456789"
PUBLISHERS = {
    "exemple.example": RegistryPublisher(
        domain="exemple.example",
        name="Éditeur Exemple",
        kind=PublisherKind.PARLIAMENT,
        trust_tier=TrustTier.OFFICIAL,
        license="etalab-2.0",
    )
}


def entry(**overrides: Any) -> EntryV1:
    data: dict[str, Any] = {
        "format": FORMAT_V1,
        "person": {"wikidata_qid": QID},
        "text": "Texte d'exemple : ces mots sont inventés pour le test.",
        "language": "fr",
        "spoken_at": "2026-11-26",
        "source": {
            "url": "https://exemple.example/compte-rendu/42",
            "kind": "parliament_record",
            "external_id": "CR-42",
            "title": "Compte rendu de la séance n° 42",
            "published_at": "2026-11",
            "publisher_domain": "exemple.example",
            "license": "etalab-2.0",
        },
        "locator": {"start_ms": 959100, "end_ms": 991400},
        "attribution": {"method": "metadata", "evidence": "id_acteur=PA000000"},
        "provenance": {
            "adapter": "an-syceron",
            "adapter_version": "1",
            "source_record_id": "4239899",
            "retrieved_at": "2026-12-02T10:00:00+00:00",
        },
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key] = data[key] | value
        else:
            data[key] = value
    data = {key: value for key, value in data.items() if value is not None}
    return EntryV1.model_validate(data)


def numbered(*entries: EntryV1) -> list[tuple[int, EntryV1]]:
    return list(enumerate(entries, start=1))


@pytest.fixture
async def importer(session_factory: async_sessionmaker[AsyncSession]) -> ImportStatements:
    uow = SqlUnitOfWork(session_factory)
    await seed_bot_users(uow, lambda: NOW)
    async with uow:
        registry_bot = await uow.users.get_by_handle("bot:registry")
        assert registry_bot is not None
        for qid, status in ((QID, PersonStatus.ACTIVE), ("Q987654321", PersonStatus.PROPOSED)):
            await uow.persons.add(
                Person(
                    id=uuid7(),
                    display_name="Personne Exemple",
                    kind=PersonKind.POLITICIAN,
                    layer=DataLayer.CURATED,
                    wikidata_qid=qid,
                    status=status,
                ),
                ChangeContext(author_id=registry_bot.id, reason="registry sync"),
            )
        await uow.commit()
    return ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers=PUBLISHERS,
        now=lambda: NOW,
        engine_version="test",
    )


async def _rows[R](session_factory: async_sessionmaker[AsyncSession], model: type[R]) -> list[R]:
    async with session_factory() as session:
        return list(await session.scalars(select(model)))


async def _count(session_factory: async_sessionmaker[AsyncSession], table: str) -> int:
    async with session_factory() as session:
        return int(await session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608


# --- Who may import ---------------------------------------------------------------------------


@pytest.mark.parametrize("handle", ["exemple_42", "bot:unknown"])
async def test_only_an_existing_bot_may_import(
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
    handle: str,
) -> None:
    if handle == "exemple_42":
        async with session_factory() as session, session.begin():
            await session.execute(
                text("INSERT INTO app_user (kind, handle) VALUES ('human', 'exemple_42')")
            )

    with pytest.raises(DomainError, match="bot"):
        await importer.run(numbered(entry()), contributor_handle=handle)

    assert await _count(session_factory, "statement") == 0


# --- Preflight: what the format alone cannot check --------------------------------------------


async def test_preflight_reports_persons_that_are_unknown_or_not_active(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    errors = await importer.preflight(
        numbered(
            entry(),
            entry(person={"wikidata_qid": "Q987654321"}),
            entry(person={"wikidata_qid": "Q111111111"}),
        )
    )

    assert [(error.line, error.field) for error in errors] == [
        (2, "person.wikidata_qid"),
        (3, "person.wikidata_qid"),
    ]
    assert await _count(session_factory, "statement") == 0


# --- A new entry ------------------------------------------------------------------------------


async def test_an_entry_becomes_a_published_statement_through_a_bot_contribution(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    report = await importer.run(numbered(entry()), contributor_handle="bot:an")

    assert (report.created, report.unchanged, report.revised, report.held_for_review) == (
        1,
        0,
        0,
        0,
    )
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.text == "Texte d'exemple : ces mots sont inventés pour le test."
    assert statement.verification_level is VerificationLevel.OFFICIAL
    assert statement.visibility is Visibility.PUBLIC
    assert statement.layer is DataLayer.CURATED
    assert statement.spoken_at == datetime(2026, 11, 26, tzinfo=UTC)
    assert statement.spoken_at_precision is DatePrecision.DAY
    assert (statement.start_ms, statement.end_ms) == (959100, 991400)
    assert statement.source_record_id == "4239899"

    [contribution] = await _rows(session_factory, ContributionRow)
    assert contribution.kind is ContributionKind.ADD_STATEMENT
    assert contribution.status is ContributionStatus.PUBLISHED
    assert contribution.payload == entry().to_json_dict()
    assert contribution.id == statement.contribution_id

    checks = await _rows(session_factory, VerificationCheckRow)
    assert {(check.kind.value, check.result.value) for check in checks} == {
        ("schema_valid", "pass"),
        ("public_figure", "pass"),
        ("publisher_allowlist", "pass"),
        ("duplicate", "pass"),
    }
    assert {check.engine_version for check in checks} == {"test"}


async def test_the_source_and_its_publisher_come_from_the_entry_and_the_registry(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(
        numbered(entry(), entry(provenance={"source_record_id": "2"}, text="Autre.")),
        contributor_handle="bot:an",
    )

    async with session_factory() as session:
        source = (
            await session.execute(
                text(
                    "SELECT s.external_id, s.title, s.license, s.published_at_precision, "
                    "p.domain, p.trust_tier FROM source s JOIN publisher p ON p.id = s.publisher_id"
                )
            )
        ).all()
    # One source for both statements; the trust tier is the registry's, never the file's.
    assert [tuple(row) for row in source] == [
        (
            "CR-42",
            "Compte rendu de la séance n° 42",
            "etalab-2.0",
            "month",
            "exemple.example",
            "official",
        )
    ]


async def test_an_entry_from_an_unknown_publisher_is_held_for_review(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    report = await importer.run(
        numbered(entry(source={"publisher_domain": "inconnu.example"})),
        contributor_handle="bot:an",
    )

    assert report.held_for_review == 1
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.visibility is Visibility.HIDDEN_PENDING
    assert statement.verification_level is VerificationLevel.PENDING


async def _source_title(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        found = await session.execute(
            text(
                "SELECT s.title, count(*) FROM source s"
                " JOIN revision r ON r.entity_type = 'source' AND r.entity_id = s.id"
                " GROUP BY s.id, s.title"
            )
        )
        return [tuple(row) for row in found]


# S20-T3: what an entry says of its source is written only by an entry its checks publish, and
# never while its statement waits for review: a source shared with public statements never
# shows what waits for a decision.
async def test_an_unchanged_held_statement_leaves_its_source_unchanged(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    held = {"publisher_domain": "inconnu.example"}
    await importer.run(numbered(entry(source=held)), contributor_handle="bot:an")

    report = await importer.run(
        numbered(entry(source=held | {"title": "Titre retenu pour relecture"})),
        contributor_handle="bot:an",
    )

    assert report.held_for_review == 1  # a newer entry, in place of the one that waited (S35b)
    assert await _source_title(session_factory) == [("Compte rendu de la séance n° 42", 1)]


# S20-T3: a source corrected by its adapter, under a statement already public, still takes the
# correction (the rule above must not stop it).
async def test_a_reimport_that_changes_only_the_source_of_a_published_entry_updates_it(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")

    report = await importer.run(
        numbered(entry(source={"title": "Compte rendu corrigé de la séance n° 42"})),
        contributor_handle="bot:an",
    )

    assert report.unchanged == 1
    assert await _source_title(session_factory) == [("Compte rendu corrigé de la séance n° 42", 2)]


MODERATION_REASONS = {
    "facts": "Faits inventés pour le test.",
    "ground": "Fondement inventé pour le test.",
    "moderator_handle": "moderatrice-exemple",
}


async def _moderation(session_factory: async_sessionmaker[AsyncSession]) -> ModerateStatement:
    """Moderation, with the moderator of ``MODERATION_REASONS`` on the site."""
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(
            AppUser(
                id=uuid7(),
                kind=UserKind.ADMIN,
                handle=MODERATION_REASONS["moderator_handle"],
                created_at=NOW,
                roles=("moderator",),
            )
        )
        await uow.commit()
    return ModerateStatement(lambda: SqlUnitOfWork(session_factory))


# S20 review: a statement hidden by a moderator waits for no review: like a statement whose words
# change (S15-B10), it takes the correction of its source, and stays hidden.
async def test_a_source_corrected_under_a_statement_hidden_by_a_moderator_is_updated(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    [statement] = await _rows(session_factory, StatementRow)
    moderate = await _moderation(session_factory)
    await moderate.run(statement.id, ModerationActionKind.HIDE, **MODERATION_REASONS)

    report = await importer.run(
        numbered(entry(source={"title": "Compte rendu corrigé de la séance n° 42"})),
        contributor_handle="bot:an",
    )

    assert report.unchanged == 1
    assert await _source_title(session_factory) == [("Compte rendu corrigé de la séance n° 42", 2)]
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.visibility is Visibility.HIDDEN_MODERATED


# S20 review: an entry whose words are unchanged changes its source only as a published entry
# would. With a publisher the registry does not know, its checks would hold it: the source stays
# as it is, under a public statement and under a moderated one alike.
@pytest.mark.parametrize("visibility", [Visibility.PUBLIC, Visibility.HIDDEN_MODERATED])
async def test_an_unchanged_entry_its_checks_would_hold_leaves_its_source_unchanged(
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
    visibility: Visibility,
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    if visibility is Visibility.HIDDEN_MODERATED:
        [statement] = await _rows(session_factory, StatementRow)
        moderate = await _moderation(session_factory)
        await moderate.run(statement.id, ModerationActionKind.HIDE, **MODERATION_REASONS)

    report = await importer.run(
        numbered(
            entry(source={"publisher_domain": "inconnu.example", "title": "Titre non vérifié"})
        ),
        contributor_handle="bot:an",
    )

    assert (report.unchanged, report.held_for_review) == (0, 1)  # it waits for a moderator (S35b)
    assert await _source_title(session_factory) == [("Compte rendu de la séance n° 42", 1)]
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.visibility is visibility
    [correction] = await _waiting(session_factory)
    assert (correction.kind, correction.target_id) == (
        ContributionKind.CORRECT_STATEMENT,
        statement.id,
    )


# --- Re-import --------------------------------------------------------------------------------


async def test_reimporting_the_same_entries_changes_nothing(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    entries = numbered(
        entry(), entry(provenance={"source_record_id": None}, text="Sans identifiant.")
    )
    await importer.run(entries, contributor_handle="bot:an")
    counts = {
        table: await _count(session_factory, table)
        for table in (
            "statement",
            "contribution",
            "revision",
            "verification_check",
            "source",
            "publisher",
        )
    }

    report = await importer.run(entries, contributor_handle="bot:an")

    assert (report.created, report.unchanged, report.revised) == (0, 2, 0)
    assert {table: await _count(session_factory, table) for table in counts} == counts


async def test_a_changed_entry_revises_its_statement_and_never_duplicates_it(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")

    report = await importer.run(
        numbered(entry(text="Texte corrigé à la source.")), contributor_handle="bot:an"
    )

    assert (report.created, report.revised) == (0, 1)
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.text == "Texte corrigé à la source."
    assert statement.current_revision == 2
    revisions = [
        row for row in await _rows(session_factory, RevisionRow) if row.entity_type == "statement"
    ]
    assert [row.revision for row in sorted(revisions, key=lambda row: row.revision)] == [1, 2]
    contributions = await _rows(session_factory, ContributionRow)
    assert sorted(row.kind.value for row in contributions) == ["add_statement", "correct_statement"]
    correction = next(
        row for row in contributions if row.kind is ContributionKind.CORRECT_STATEMENT
    )
    assert correction.target_id == statement.id


# S15-B10: a source that corrects its text does not undo a decision of moderation.
async def test_a_reimport_does_not_lift_a_moderation_decision(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    hidden_text, removed_text = entry().text, "Autre texte d'exemple, inventé lui aussi."
    removed_record = {"source_record_id": "4239900"}
    await importer.run(
        numbered(entry(), entry(text=removed_text, provenance=removed_record)),
        contributor_handle="bot:an",
    )
    moderate = await _moderation(session_factory)
    reasons = MODERATION_REASONS

    async def stored() -> tuple[StatementRow, StatementRow]:
        by_text = {row.source_record_id: row for row in await _rows(session_factory, StatementRow)}
        return by_text["4239899"], by_text["4239900"]

    hidden, removed = await stored()
    await moderate.run(hidden.id, ModerationActionKind.HIDE, **reasons)
    await moderate.run(removed.id, ModerationActionKind.REMOVE_LEGAL, **reasons)
    passages_of_removed = {
        row.id for row in await _rows(session_factory, PassageRow) if row.statement_id == removed.id
    }
    contributions = await _count(session_factory, "contribution")
    corrected = numbered(
        entry(text="Texte corrigé à la source."),
        entry(text="Autre texte, corrigé à la source lui aussi.", provenance=removed_record),
    )

    report = await importer.run(corrected, contributor_handle="bot:an")

    assert (report.entries, report.revised, report.withheld) == (2, 1, 1)
    assert (report.created, report.unchanged, report.held_for_review, report.rejected) == (
        0,
        0,
        0,
        0,
    )
    hidden, removed = await stored()
    # The correction of the source is applied, and the statement stays hidden, its passages too.
    assert hidden.text == "Texte corrigé à la source." != hidden_text
    assert (hidden.visibility, hidden.current_revision) == (Visibility.HIDDEN_MODERATED, 3)
    passages = await _rows(session_factory, PassageRow)
    assert {
        (row.visibility, row.is_searchable) for row in passages if row.statement_id == hidden.id
    } == {(Visibility.HIDDEN_MODERATED, False)}
    # Nothing at all happens to a statement removed for a legal reason: no correction, no
    # contribution, no new cut.
    assert removed.text == removed_text
    assert (removed.visibility, removed.current_revision) == (Visibility.REMOVED_LEGAL, 2)
    assert {row.id for row in passages if row.statement_id == removed.id} == passages_of_removed
    assert await _count(session_factory, "contribution") == contributions + 1
    corrections = [
        row.target_id for row in await _rows(session_factory, ContributionRow) if row.target_id
    ]
    assert corrections == [hidden.id]

    # Importing the same file again: the removed statement is withheld again, nothing is written.
    again = await importer.run(corrected, contributor_handle="bot:an")
    assert (again.entries, again.unchanged, again.withheld, again.revised) == (2, 1, 1, 0)
    assert await _count(session_factory, "contribution") == contributions + 1
    assert await _export(session_factory) == []  # neither is public

    # Restored, the statement shows the corrected words.
    await moderate.run(hidden.id, ModerationActionKind.RESTORE, **reasons)
    assert [item["text"] for item in await _export(session_factory)] == [
        "Texte corrigé à la source."
    ]


# S15 review: the legal removal is about the words of the person, not about a record of one
# file. The same words arriving under another record ID, or from another source, stay out.
async def test_words_removed_for_a_legal_reason_do_not_come_back_under_another_record(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(
            AppUser(
                id=uuid7(),
                kind=UserKind.ADMIN,
                handle="moderatrice-exemple",
                created_at=NOW,
                roles=("moderator",),
            )
        )
        await uow.commit()
    [removed] = await _rows(session_factory, StatementRow)
    await ModerateStatement(lambda: SqlUnitOfWork(session_factory)).run(
        removed.id,
        ModerationActionKind.REMOVE_LEGAL,
        facts="Faits inventés pour le test.",
        ground="Fondement inventé pour le test.",
        moderator_handle="moderatrice-exemple",
    )
    contributions = await _count(session_factory, "contribution")
    elsewhere = {"url": "https://exemple.example/compte-rendu/43", "external_id": "CR-43"}

    report = await importer.run(
        numbered(
            entry(provenance={"source_record_id": "4239899-bis"}),  # another record, same source
            entry(source=elsewhere),  # the same record ID in another source
            entry(source=elsewhere, provenance={"source_record_id": None}),  # no record ID
            entry(text="D'autres mots inventés, jamais retirés.", source=elsewhere),
        ),
        contributor_handle="bot:an",
    )

    assert (report.entries, report.withheld, report.created) == (4, 3, 1)
    stored = await _rows(session_factory, StatementRow)
    assert sorted((row.visibility, row.text == removed.text) for row in stored) == [
        (Visibility.PUBLIC, False),
        (Visibility.REMOVED_LEGAL, True),
    ]
    # Only the entry that was written made a contribution.
    assert await _count(session_factory, "contribution") == contributions + 1


async def test_an_entry_without_record_id_is_found_again_by_its_text(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    without_id = entry(provenance={"source_record_id": None})
    await importer.run(numbered(without_id), contributor_handle="bot:an")

    report = await importer.run(numbered(without_id), contributor_handle="bot:an")

    assert report.unchanged == 1
    assert await _count(session_factory, "statement") == 1


# --- A statement a contribution wrote (S21, ADR-0034 point 8) --------------------------------

COMMUNITY_PAGE = "https://exemple.example/entretien/7"


async def _community_statement(session_factory: async_sessionmaker[AsyncSession]) -> StatementRow:
    """The statement a checked contribution of a person's account wrote, as the verification
    writes it."""
    account = AppUser(id=uuid7(), kind=UserKind.HUMAN, handle="camille-fictive", created_at=NOW)
    written = entry(
        text="Mots lus sur la page, inventés eux aussi pour le test.",
        spoken_at=None,
        locator=None,
        source={"url": COMMUNITY_PAGE, "external_id": None, "title": "Titre lu sur la page"},
        provenance={"adapter": "contribution", "source_record_id": None},
    )
    contribution = Contribution(
        id=ContributionId(uuid7()),
        contributor_id=account.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload=written.to_json_dict(),
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
        decided_at=NOW,
    )
    writer = EntryWriter(publishers=PUBLISHERS)
    async with SqlUnitOfWork(session_factory) as uow:
        registry = await uow.users.get_by_handle("bot:registry")
        person = await uow.persons.get_by_wikidata_qid(QID)
        assert registry is not None
        assert person is not None
        await uow.users.add(account)
        await uow.contributions.add(contribution)
        publisher_id, _ = await writer.publisher(
            uow, written, ChangeContext(author_id=registry.id, reason="registry")
        )
        await writer.create_contributed(
            uow,
            written,
            person=person,
            contribution=contribution,
            decision=PublicationDecision(
                status=ContributionStatus.PUBLISHED,
                verification_level=VerificationLevel.AUTO_VERIFIED,
                visibility=Visibility.PUBLIC,
            ),
            publisher_id=publisher_id,
            engine_version="test",
        )
        await uow.commit()
    [statement] = await _rows(session_factory, StatementRow)
    return statement


def _seen(row: StatementRow) -> tuple[Any, ...]:
    return (
        row.text,
        row.layer,
        row.contributor_id,
        row.verification_level,
        row.visibility,
        row.spoken_at,
        row.current_revision,
        row.source_id,
    )


# An entry that meets, on its source, the record of a statement a contribution wrote leaves it as
# it is, and writes nothing: neither its words nor its source change, and no contribution is made.
# It is counted as withheld, like the entry of a statement removed for a legal reason: left alone.
# (The same words met under another record of the source are a follow-up of ADR-0034.)
@pytest.mark.parametrize("words", ["the same", "corrected"])
async def test_an_import_never_revises_a_community_statement(
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
    words: str,
) -> None:
    community = await _community_statement(session_factory)
    seen = _seen(community)
    passages = {row.id for row in await _rows(session_factory, PassageRow)}
    counts = [await _count(session_factory, table) for table in ("revision", "contribution")]
    meeting = entry(
        text=community.text if words == "the same" else "Mots corrigés par un import, inventés.",
        source={"url": COMMUNITY_PAGE, "external_id": None},
        provenance={"source_record_id": community.source_record_id},
    )

    report = await importer.run(numbered(meeting), contributor_handle="bot:an")

    assert (report.entries, report.withheld) == (1, 1)
    [after] = await _rows(session_factory, StatementRow)
    assert _seen(after) == seen
    assert after.layer is DataLayer.COMMUNITY
    assert {row.id for row in await _rows(session_factory, PassageRow)} == passages
    assert [await _count(session_factory, table) for table in ("revision", "contribution")] == (
        counts
    )


# --- Segmentation into passages (S06) ----------------------------------------------------------

LONG_TEXT = " ".join(" ".join(["Phrase", *["inventée"] * 39]) + "." for _ in range(10))


async def _passages(
    session_factory: async_sessionmaker[AsyncSession], statement_id: Any
) -> list[PassageRow]:
    async with session_factory() as session:
        return list(
            await session.scalars(
                select(PassageRow)
                .where(PassageRow.statement_id == statement_id)
                .order_by(PassageRow.ordinal)
            )
        )


# F1
async def test_an_imported_statement_is_segmented_in_the_same_transaction(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    held = entry(
        text="Un éditeur inconnu : la prise de parole attend une relecture.",
        source={"url": "https://inconnu.example/1", "external_id": None},
        provenance={"source_record_id": "held"},
    )
    held = held.model_copy(
        update={"source": held.source.model_copy(update={"publisher_domain": "inconnu.example"})}
    )

    report = await importer.run(numbered(entry(text=LONG_TEXT), held), contributor_handle="bot:an")

    assert (report.created, report.held_for_review) == (1, 1)
    statements = {row.text: row for row in await _rows(session_factory, StatementRow)}
    published = await _passages(session_factory, statements[LONG_TEXT].id)
    assert [row.text for row in published] == [
        LONG_TEXT[span.start : span.end] for span in passage_spans(LONG_TEXT)
    ]
    assert {row.segmenter_version for row in published} == {SEGMENTER_VERSION}
    # A statement waiting for review has its passages too, hidden like it.
    [waiting] = await _passages(session_factory, statements[held.text].id)
    assert waiting.visibility is Visibility.HIDDEN_PENDING


# F2
async def test_a_revised_statement_is_segmented_again(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry(text=LONG_TEXT)), contributor_handle="bot:an")

    await importer.run(
        numbered(entry(text="Texte corrigé à la source.")), contributor_handle="bot:an"
    )

    [statement] = await _rows(session_factory, StatementRow)
    assert [row.text for row in await _passages(session_factory, statement.id)] == [
        "Texte corrigé à la source."
    ]


# F3
async def test_reimporting_unchanged_entries_keeps_the_passages(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry(text=LONG_TEXT)), contributor_handle="bot:an")
    before = {row.id for row in await _rows(session_factory, PassageRow)}

    await importer.run(numbered(entry(text=LONG_TEXT)), contributor_handle="bot:an")

    assert {row.id for row in await _rows(session_factory, PassageRow)} == before
    assert len(before) == 3


# --- Export: the same format, back (docs/11-format-entree.md §11.7) ---------------------------


async def _export(session_factory: async_sessionmaker[AsyncSession]) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    exporter = ExportStatements(lambda: SqlUnitOfWork(session_factory), batch_size=2)
    count = await exporter.run(written.append)
    assert count == len(written)
    return written


async def test_export_gives_back_the_imported_public_entries(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    with_record = entry()
    without_record = entry(
        text="Une autre phrase inventée.",
        spoken_at="2026",
        locator=None,
        attribution={"evidence": None},
        provenance={"source_record_id": None},
    )
    other_source = entry(
        text="Une troisième phrase inventée.",
        spoken_at=None,
        source={
            "url": "https://exemple.example/b",
            "external_id": None,
            "title": None,
            "published_at": None,
        },
        provenance={"source_record_id": "7"},
    )
    held = entry(source={"publisher_domain": "inconnu.example", "external_id": "CR-43"})
    await importer.run(
        numbered(with_record, without_record, other_source, held), contributor_handle="bot:an"
    )

    exported = await _export(session_factory)

    # The held entry is not public, so it is not exported.
    assert exported == [
        with_record.to_json_dict(),
        without_record.to_json_dict(),
        other_source.to_json_dict(),
    ]


async def test_export_follows_a_correction(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    corrected = entry(text="Texte corrigé à la source.", provenance={"adapter_version": "2"})
    await importer.run(numbered(corrected), contributor_handle="bot:an")

    assert await _export(session_factory) == [corrected.to_json_dict()]


async def test_rerunning_a_held_correction_adds_nothing(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    unknown = {"publisher_domain": "inconnu.example"}
    await importer.run(numbered(entry(source=unknown)), contributor_handle="bot:an")
    changed = entry(source=unknown, text="Texte corrigé, en attente de revue.")
    await importer.run(numbered(changed), contributor_handle="bot:an")
    contributions = await _count(session_factory, "contribution")
    checks = await _count(session_factory, "verification_check")

    report = await importer.run(numbered(changed), contributor_handle="bot:an")

    # The same correction is already waiting for review: it is not queued a second time.
    assert report.held_for_review == 1
    assert await _count(session_factory, "contribution") == contributions == 2
    assert await _count(session_factory, "verification_check") == checks


# --- What waits for a moderator (S35b) ----------------------------------------------------------

UNKNOWN = {"publisher_domain": "inconnu.example"}  # a publisher the registry does not know


async def _waiting(session_factory: async_sessionmaker[AsyncSession]) -> list[ContributionRow]:
    """The items of the imports that wait for a moderator."""
    return [
        row
        for row in await _rows(session_factory, ContributionRow)
        if row.status is ContributionStatus.AWAITING_REVIEW
    ]


async def _refuse(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """What a moderator's refusal leaves: the item refused, and a statement never public marked
    as refused (``ReviewImports.reject``)."""
    [item] = await _waiting(session_factory)
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE contribution SET status = 'rejected' WHERE id = :id"), {"id": item.id}
        )
        await session.execute(
            text(
                "UPDATE statement SET verification_level = 'rejected'"
                " WHERE visibility = 'hidden_pending'"
            )
        )


def _now_official(session_factory: async_sessionmaker[AsyncSession]) -> ImportStatements:
    """The import once the registry knows the publisher of ``UNKNOWN`` as an official one."""
    known = RegistryPublisher(
        domain=UNKNOWN["publisher_domain"],
        name="Éditeur Inconnu",
        kind=PublisherKind.PARLIAMENT,
        trust_tier=TrustTier.OFFICIAL,
        license="etalab-2.0",
    )
    return ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers=PUBLISHERS | {known.domain: known},
        now=lambda: NOW,
        engine_version="test",
    )


# S35b-2: a source is shared by every statement of its sitting: its change waits once.
async def test_a_held_change_of_a_source_waits_once_for_all_its_statements(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    def sitting(**source: str) -> list[tuple[int, EntryV1]]:
        return numbered(
            *(
                entry(
                    text=f"Prise de parole inventée n° {n}.",
                    provenance={"source_record_id": str(n)},
                    source=source,
                )
                for n in range(10)
            )
        )

    await importer.run(sitting(), contributor_handle="bot:an")

    report = await importer.run(
        sitting(**UNKNOWN, title="Titre à relire"), contributor_handle="bot:an"
    )
    newer = await importer.run(
        sitting(**UNKNOWN, title="Autre titre à relire"), contributor_handle="bot:an"
    )

    assert report.held_for_review == newer.held_for_review == 10
    [item] = await _waiting(session_factory)  # the newer change, in place of the first
    assert item.payload["source"]["title"] == "Autre titre à relire"
    assert await _source_title(session_factory) == [("Compte rendu de la séance n° 42", 1)]


# S35b-3: a newer download, or a newer adapter, is not another entry.
@pytest.mark.parametrize("words", [None, "Texte corrigé, en attente de relecture."])
async def test_the_same_entry_downloaded_again_does_not_wait_twice(
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
    words: str | None,
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    held: dict[str, Any] = {"source": UNKNOWN} | ({} if words is None else {"text": words})
    await importer.run(numbered(entry(**held)), contributor_handle="bot:an")
    [item] = await _waiting(session_factory)

    again = await importer.run(
        numbered(
            entry(
                **held,
                provenance={"retrieved_at": "2026-12-20T10:00:00+00:00", "adapter_version": "2"},
            )
        ),
        contributor_handle="bot:an",
    )

    assert again.held_for_review == 1
    assert [row.id for row in await _waiting(session_factory)] == [item.id]
    assert await _count(session_factory, "contribution") == 2


# S35b-4: one item waits per statement: the newest entry.
async def test_a_newer_entry_replaces_the_one_that_waited(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry(source=UNKNOWN)), contributor_handle="bot:an")
    [first] = await _waiting(session_factory)

    for words in ("Première correction.", "Seconde correction."):
        await importer.run(numbered(entry(source=UNKNOWN, text=words)), contributor_handle="bot:an")

    [item] = await _waiting(session_factory)
    assert item.payload["text"] == "Seconde correction."
    replaced = [row for row in await _rows(session_factory, ContributionRow) if row.id != item.id]
    assert first.id in {row.id for row in replaced}
    assert {(row.status, row.decision_reason) for row in replaced} == {
        (ContributionStatus.WITHDRAWN, "replaced by a newer entry")
    }
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.text == entry().text  # nothing is written before a decision
    assert statement.visibility is Visibility.HIDDEN_PENDING


# S35b-4: a source that takes its change back leaves nothing to decide.
async def test_an_entry_as_the_site_shows_it_closes_the_correction_that_waited(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    await importer.run(
        numbered(entry(source=UNKNOWN, text="À relire.")), contributor_handle="bot:an"
    )
    assert len(await _waiting(session_factory)) == 1

    report = await importer.run(numbered(entry()), contributor_handle="bot:an")

    assert report.unchanged == 1
    assert await _waiting(session_factory) == []


# S35b-5: a refused entry does not come back at each import.
@pytest.mark.parametrize("known", ["never public", "public, words", "public, source"])
async def test_a_refused_entry_is_withheld_at_the_next_import(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession], known: str
) -> None:
    if known != "never public":
        await importer.run(numbered(entry()), contributor_handle="bot:an")
    words = {"text": "Texte à relire."} if known == "public, words" else {}
    held = {"source": UNKNOWN, **words}
    await importer.run(numbered(entry(**held)), contributor_handle="bot:an")
    await _refuse(session_factory)
    contributions = await _count(session_factory, "contribution")

    report = await importer.run(
        numbered(entry(**held, provenance={"retrieved_at": "2026-12-20T10:00:00+00:00"})),
        contributor_handle="bot:an",
    )

    assert (report.entries, report.withheld) == (1, 1)
    assert await _waiting(session_factory) == []
    assert await _count(session_factory, "contribution") == contributions


# S35b-6: nothing an import does lifts a refusal: other words of a refused statement wait for a
# moderator, even from a publisher that is official now; the same words stay refused.
async def test_other_words_of_a_refused_statement_wait_whatever_the_checks_say(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await importer.run(numbered(entry(source=UNKNOWN)), contributor_handle="bot:an")
    await _refuse(session_factory)

    changed = entry(text="Texte corrigé à la source.")
    report = await importer.run(numbered(changed), contributor_handle="bot:an")
    again = await importer.run(numbered(changed), contributor_handle="bot:an")

    assert report.held_for_review == again.held_for_review == 1
    [item] = await _waiting(session_factory)
    assert item.payload["text"] == "Texte corrigé à la source."
    [statement] = await _rows(session_factory, StatementRow)
    assert (statement.text, statement.visibility) == (entry().text, Visibility.HIDDEN_PENDING)


# Review of S35b: nor does the registry lift it: a refused correction, or a refused change of a
# source, stays refused once its publisher is official, for every statement of the source.
@pytest.mark.parametrize("text_", ["Texte à relire.", entry().text], ids=["words", "source"])
async def test_a_refused_correction_stays_refused_once_its_publisher_is_official(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession], text_: str
) -> None:
    other = {"text": "Autre propos.", "provenance": {"source_record_id": "2"}}
    refused = UNKNOWN | {"title": "Titre refusé"}
    await importer.run(numbered(entry(), entry(**other)), contributor_handle="bot:an")
    await importer.run(numbered(entry(text=text_, source=refused)), contributor_handle="bot:an")
    await _refuse(session_factory)

    entries = [entry(text=text_, source=refused)]
    if text_ == entry().text:
        entries.append(entry(**other, source=refused))
    report = await _now_official(session_factory).run(
        numbered(*entries), contributor_handle="bot:an"
    )

    assert report.withheld == len(entries)
    assert {row.text for row in await _rows(session_factory, StatementRow)} == {
        entry().text,
        "Autre propos.",
    }
    async with session_factory() as session:
        assert await session.scalar(text("SELECT title FROM source")) == entry().source.title


# Review of S35b: words the newest entry no longer says cannot be approved any more, though its
# source still changes.
async def test_a_correction_the_source_took_back_no_longer_waits(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    changed = UNKNOWN | {"title": "Titre à relire"}
    await importer.run(numbered(entry()), contributor_handle="bot:an")
    await importer.run(
        numbered(entry(text="Texte à relire.", source=changed)), contributor_handle="bot:an"
    )

    report = await importer.run(numbered(entry(source=changed)), contributor_handle="bot:an")

    assert report.held_for_review == 1
    [item] = await _waiting(session_factory)
    assert (item.payload["text"], item.payload["source"]["title"]) == (
        entry().text,
        "Titre à relire",
    )


# S35b-7: what waited only for its publisher is published once the registry says it is official.
@pytest.mark.parametrize("words", [None, "Texte corrigé à la source."])
async def test_an_entry_its_checks_publish_now_is_published_and_no_longer_waits(
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
    words: str | None,
) -> None:
    await importer.run(numbered(entry(source=UNKNOWN)), contributor_handle="bot:an")
    changed = {} if words is None else {"text": words}

    report = await _now_official(session_factory).run(
        numbered(entry(source=UNKNOWN, **changed)), contributor_handle="bot:an"
    )

    assert report.revised == 1
    assert await _waiting(session_factory) == []
    [statement] = await _rows(session_factory, StatementRow)
    assert statement.text == (words or entry().text)
    assert (statement.visibility, statement.verification_level) == (
        Visibility.PUBLIC,
        VerificationLevel.OFFICIAL,
    )
    assert {row.visibility for row in await _rows(session_factory, PassageRow)} == {
        Visibility.PUBLIC
    }


# S35b-8: a moderator's decision and an import that writes the same bot's entries never cross.
async def test_an_import_waits_for_a_decision_that_holds_its_bot(
    importer: ImportStatements, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with SqlUnitOfWork(session_factory) as deciding:
        bot = await deciding.users.get_by_handle("bot:an")
        assert bot is not None
        await deciding.users.hold(bot.id)
        running = asyncio.create_task(importer.run(numbered(entry()), contributor_handle="bot:an"))
        done, _ = await asyncio.wait({running}, timeout=0.5)
        assert not done
        assert await _count(session_factory, "statement") == 0

    assert (await running).created == 1
