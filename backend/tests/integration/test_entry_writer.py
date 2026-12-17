# SPDX-License-Identifier: AGPL-3.0-or-later
"""The writing of a checked contribution (roadmap S21, ADR-0034 point 8): create only, in the
community layer, in the name of its contributor; a source a public statement shows never
changes.

Synthetic data only: a fictional person, a fictional account and fictional sites.
"""

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.test_import_statements import NOW, PUBLISHERS, QID, entry, numbered

from paroles.adapters.db.models import PassageRow, RevisionRow, SourceRow, StatementRow
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.entry_writer import EntryWriter
from paroles.application.import_statements import ImportStatements
from paroles.application.seed import seed_bot_users
from paroles.domain.contribution import PublicationDecision
from paroles.domain.entities import AppUser, Contribution, Person, Statement
from paroles.domain.entry_format import FORMAT_V1, EntryV1
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import ContributionId, UserId, uuid7
from paroles.domain.segmentation import SEGMENTER_VERSION
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

PAGE = "https://exemple.example/compte-rendu/42"
TYPED = "Ces mots sont inventes pour le test, tapes sans accents."
READ = "Ces mots sont inventés pour le test, lus sur la page."
REASON = "contribution checked by paroles-verifier test"
PUBLISHED = PublicationDecision(
    status=ContributionStatus.PUBLISHED,
    verification_level=VerificationLevel.AUTO_VERIFIED,
    visibility=Visibility.PUBLIC,
)
WRITER = EntryWriter(publishers=PUBLISHERS)


def checked(**source: Any) -> EntryV1:
    """A contribution's entry as its checks leave it: the page's words, address and title."""
    return EntryV1.model_validate(
        {
            "format": FORMAT_V1,
            "person": {"wikidata_qid": QID},
            "text": READ,
            "language": "fr",
            "source": {
                "url": PAGE,
                "kind": "press_article",
                "title": "Titre lu sur la page",
                "publisher_domain": "exemple.example",
                "license": "all-rights-reserved",
            }
            | source,
            "attribution": {"method": "manual"},
            "provenance": {
                "adapter": "contribution",
                "adapter_version": "1",
                "retrieved_at": "2026-12-02T11:00:00+00:00",
            },
        }
    )


class Site:
    """A database with the bots, one active person and one contributor's account."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory
        self.account = AppUser(
            id=UserId(uuid7()), kind=UserKind.HUMAN, handle="camille-fictive", created_at=NOW
        )

    async def person(self) -> Person:
        async with SqlUnitOfWork(self.session_factory) as uow:
            found = await uow.persons.get_by_wikidata_qid(QID)
        assert found is not None
        return found

    async def contribution(self, typed: str = TYPED) -> Contribution:
        """A contribution of the account its checks have just published."""
        payload = checked().to_json_dict() | {"text": typed}
        contribution = Contribution(
            id=ContributionId(uuid7()),
            contributor_id=self.account.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload=payload,
            created_at=NOW,
            status=ContributionStatus.PUBLISHED,
            decided_at=NOW,
        )
        async with SqlUnitOfWork(self.session_factory) as uow:
            await uow.contributions.add(contribution)
            await uow.commit()
        return contribution

    async def write(
        self,
        written: EntryV1,
        contribution: Contribution,
        decision: PublicationDecision = PUBLISHED,
    ) -> Statement:
        """What the verification does once a contribution is published."""
        person = await self.person()
        async with SqlUnitOfWork(self.session_factory) as uow:
            registry = await uow.users.get_by_handle("bot:registry")
            assert registry is not None
            publisher_id, _ = await WRITER.publisher(
                uow, written, ChangeContext(author_id=registry.id, reason="registry")
            )
            stored = await WRITER.create_contributed(
                uow,
                written,
                person=person,
                contribution=contribution,
                decision=decision,
                publisher_id=publisher_id,
                engine_version="test",
            )
            await uow.commit()
        return stored

    def importer(self) -> ImportStatements:
        return ImportStatements(
            lambda: SqlUnitOfWork(self.session_factory),
            publishers=PUBLISHERS,
            now=lambda: NOW,
            engine_version="test",
        )

    async def rows[R](self, model: type[R]) -> list[R]:
        async with self.session_factory() as session:
            return list(await session.scalars(select(model)))

    async def revisions(self, entity_type: str) -> list[tuple[int, Any, str, Any]]:
        return sorted(
            (row.revision, row.author_id, row.reason, row.contribution_id)
            for row in await self.rows(RevisionRow)
            if row.entity_type == entity_type
        )


@pytest.fixture
async def site(session_factory: async_sessionmaker[AsyncSession]) -> Site:
    made = Site(session_factory)
    uow = SqlUnitOfWork(session_factory)
    await seed_bot_users(uow, lambda: NOW)
    async with uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        await uow.persons.add(
            Person(
                id=uuid7(),
                display_name="Camille Fictive",
                kind=PersonKind.POLITICIAN,
                layer=DataLayer.CURATED,
                wikidata_qid=QID,
            ),
            ChangeContext(author_id=registry.id, reason="registry sync"),
        )
        await uow.users.add(made.account)
        await uow.commit()
    return made


async def test_a_checked_contribution_creates_a_community_statement_in_its_contributors_name(
    site: Site,
) -> None:
    contribution = await site.contribution()

    stored = await site.write(checked(), contribution)

    [statement] = await site.rows(StatementRow)
    assert statement.id == stored.id
    # The page's words, never what the contributor typed.
    assert statement.text == READ != contribution.payload["text"]
    assert (statement.layer, statement.contributor_id, statement.contribution_id) == (
        DataLayer.COMMUNITY,
        site.account.id,
        contribution.id,
    )
    assert statement.source_record_id == str(contribution.id)
    assert (statement.verification_level, statement.visibility) == (
        VerificationLevel.AUTO_VERIFIED,
        Visibility.PUBLIC,
    )
    # Cut into passages in the same transaction.
    passages = await site.rows(PassageRow)
    assert passages
    assert {(row.statement_id, row.segmenter_version) for row in passages} == {
        (statement.id, SEGMENTER_VERSION)
    }
    [source] = await site.rows(SourceRow)
    assert (source.id, source.layer, source.origin) == (
        statement.source_id,
        DataLayer.COMMUNITY,
        OriginKind.CONTRIBUTION,
    )
    assert (source.canonical_url, source.title, source.license) == (
        PAGE,
        "Titre lu sur la page",
        "all-rights-reserved",
    )
    assert source.publisher_id is not None
    assert source.published_at is None  # no date is ever guessed
    # Every revision is the contributor's, with the version of the checks.
    written = (1, site.account.id, REASON, contribution.id)
    assert await site.revisions("statement") == [written]
    assert await site.revisions("source") == [written]


async def test_two_contributions_on_one_page_share_its_source(site: Site) -> None:
    await site.write(checked(), await site.contribution())

    await site.write(
        checked(title="Un autre titre"), await site.contribution("D'autres mots inventés.")
    )

    statements = await site.rows(StatementRow)
    [source] = await site.rows(SourceRow)
    assert {row.source_id for row in statements} == {source.id}
    assert source.title == "Titre lu sur la page"  # a public statement shows it: never changed


# ADR-0034 point 8: a source a public statement shows never changes, whoever wrote it; the same
# address is the same source, whatever its external id.
async def test_a_contribution_never_changes_a_source_a_public_statement_shows(
    site: Site,
) -> None:
    await site.importer().run(numbered(entry()), contributor_handle="bot:an")
    [before] = await site.rows(SourceRow)
    revisions = await site.revisions("source")

    stored = await site.write(checked(), await site.contribution())

    [after] = await site.rows(SourceRow)
    assert stored.source_id == before.id
    assert (after.title, after.external_id, after.layer, after.origin) == (
        "Compte rendu de la séance n° 42",
        "CR-42",
        DataLayer.CURATED,
        OriginKind.BULK_IMPORT,
    )
    assert await site.revisions("source") == revisions


@pytest.mark.parametrize(
    ("read", "title"),
    [
        ("Titre lu sur la page", "Titre lu sur la page"),
        (None, "Compte rendu de la séance n° 42"),  # what the page did not give is kept
    ],
)
async def test_a_source_no_public_statement_shows_takes_what_was_read_on_the_page(
    site: Site, read: str | None, title: str
) -> None:
    unknown = {"publisher_domain": "inconnu.example"}
    report = await site.importer().run(numbered(entry(source=unknown)), contributor_handle="bot:an")
    assert report.held_for_review == 1  # its only statement waits for review
    contribution = await site.contribution()

    stored = await site.write(checked(title=read), contribution)

    [source] = await site.rows(SourceRow)
    assert stored.source_id == source.id
    assert source.title == title
    assert source.publisher_id is not None  # the publisher of the page's address
    assert (source.external_id, source.layer, source.origin) == (
        "CR-42",
        DataLayer.CURATED,
        OriginKind.BULK_IMPORT,
    )
    [*_, last] = await site.revisions("source")
    assert last == (2, site.account.id, REASON, contribution.id)


async def test_only_a_published_contribution_writes_and_only_once(site: Site) -> None:
    contribution = await site.contribution()
    held = PublicationDecision(
        status=ContributionStatus.AWAITING_REVIEW,
        verification_level=VerificationLevel.PENDING,
        visibility=Visibility.HIDDEN_PENDING,
    )

    with pytest.raises(InvariantViolationError, match="only a published contribution"):
        await site.write(checked(), contribution, held)
    assert await site.rows(StatementRow) == []

    await site.write(checked(), contribution)
    with pytest.raises(InvariantViolationError, match="writes its statement once"):
        await site.write(checked(), contribution)
    assert len(await site.rows(StatementRow)) == 1


async def test_the_entry_names_the_person_written(site: Site) -> None:
    other = checked().to_json_dict() | {"person": {"wikidata_qid": "Q987654321"}}

    with pytest.raises(InvariantViolationError, match="another person"):
        await site.write(EntryV1.model_validate(other), await site.contribution())
    assert await site.rows(StatementRow) == []
