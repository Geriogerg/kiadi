# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public profile of a contributor (roadmap S24, ADR-0035; docs/03-architecture.md §3.7.4):
their handle, the month they joined, how many of their statements are published and how many
moderation removed, and the list of the published ones, as the default search shows them.
Nothing that waits, was refused or withdrawn. Fictional persons and invented words only."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration import test_api_contributions as contributions
from tests.integration.test_api_contributions import Persons, words

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.seed import seed_bot_users
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import ContributionId, SourceId, StatementId, UserId, uuid7
from paroles.ports.repositories import ChangeContext

from .conftest import AUTH_SECRET, HANDLE, Api, account_api, an_account, as_recording

pytestmark = pytest.mark.integration
persons = contributions.persons  # the fictional persons of the contributions' tests (a fixture)

JOINED = datetime(2026, 11, 3, 10, 0, tzinfo=UTC)
PUBLISHED = "Ces mots sont inventés pour le test : il faut rouvrir la gare numéro {n}."
NEVER = "Marqueur-jamais-public : {what}."


@pytest.fixture
def api(migrated_url: str, app_url: str) -> Api:
    return account_api(migrated_url, app_url, None)


async def contributed(
    session_factory: async_sessionmaker[AsyncSession],
    contributor: AppUser,
    person: Person,
    text: str,
    *,
    visibility: Visibility = Visibility.PUBLIC,
    level: VerificationLevel = VerificationLevel.AUTO_VERIFIED,
    day: int | None = None,
) -> StatementId:
    """A statement a contributor brought, as the worker writes it once decided."""
    context = ChangeContext(author_id=contributor.id, reason="test")
    async with SqlUnitOfWork(session_factory) as uow:
        source = Source(
            id=SourceId(uuid7()),
            kind=SourceKind.PRESS_ARTICLE,
            canonical_url=f"https://www.journal-exemple.fr/article-{uuid7()}",
            layer=DataLayer.COMMUNITY,
            origin=OriginKind.CONTRIBUTION,
            title="Un article fictif",
            license="all-rights-reserved",
        )
        await uow.sources.add(source, context)
        decided = Contribution(
            id=ContributionId(uuid7()),
            contributor_id=contributor.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={"text": text},
            created_at=JOINED,
            status=ContributionStatus.PUBLISHED,
        )
        await uow.contributions.add(decided)
        statement = await uow.statements.add(
            Statement(
                id=StatementId(uuid7()),
                source_id=source.id,
                person_id=person.id,
                text=text,
                language="fr",
                spoken_at=None if day is None else datetime(2026, 11, day, tzinfo=UTC),
                spoken_at_precision=None if day is None else DatePrecision.DAY,
                layer=DataLayer.COMMUNITY,
                verification_level=level,
                visibility=visibility,
                contribution_id=decided.id,
                contributor_id=contributor.id,
            ),
            ChangeContext(author_id=contributor.id, reason="test", contribution_id=decided.id),
        )
        await uow.commit()
    return statement.id


# S24-A5 (Q3 of the plan): a profile shows the handle, the month the account joined, its counts,
# and its published statements as the default search shows them (newest first, a page at a
# time), each with its person and its source.
async def test_a_profile_shows_its_published_statements(
    api: Api, persons: Persons, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    camille = await an_account(session_factory)
    ids = [
        await contributed(session_factory, camille, persons.active, PUBLISHED.format(n=n), day=n)
        for n in (1, 2, 3)
    ]
    async with api() as client:
        first = await client.get(f"/v1/users/{HANDLE}", params={"limit": 2})
        second = await client.get(
            f"/v1/users/{HANDLE}", params={"limit": 2, "cursor": first.json()["next_cursor"]}
        )

    assert first.status_code == 200, first.text
    assert first.headers["x-robots-tag"] == "noindex"
    profile = first.json()
    assert {key: profile[key] for key in ("handle", "deleted", "published", "moderated")} == {
        "handle": HANDLE,
        "deleted": False,
        "published": 3,
        "moderated": 0,
    }
    assert profile["since"] == camille.created_at.strftime("%Y-%m")
    assert [item["statement_id"] for item in profile["statements"]] == [str(ids[2]), str(ids[1])]
    assert [item["statement_id"] for item in second.json()["statements"]] == [str(ids[0])]
    assert second.json()["next_cursor"] is None
    item = profile["statements"][0]
    assert item["person"] == {"id": str(persons.active.id), "name": "Personne Exemple"}
    assert item["spoken_date"] == "2026-11-03"
    assert item["verification_level"] == "auto_verified"
    assert item["excerpt"]["text"] == PUBLISHED.format(n=3)
    assert item["source"]["kind"] == "press_article"
    assert item["source"]["url"].startswith("https://www.journal-exemple.fr/article-")
    assert item["moment"] is None


# S22 (CLAUDE.md principle 1): words a contributor brought from a recording are listed on their
# profile with their moment.
async def test_a_profile_gives_the_moment_of_a_video(
    api: Api, persons: Persons, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    camille = await an_account(session_factory)
    statement_id = await contributed(
        session_factory, camille, persons.active, PUBLISHED.format(n=1), day=1
    )
    await as_recording(session_factory, statement_id, moment=(65_000, 90_000))

    async with api() as client:
        response = await client.get(f"/v1/users/{HANDLE}")

    assert response.status_code == 200, response.text
    [item] = response.json()["statements"]
    assert item["source"]["kind"] == "video"
    assert item["moment"] == {"start_ms": 65_000, "end_ms": 90_000}


# S24-A5 (ADR-0033 point 10): what waits, was refused or withdrawn is neither listed nor counted;
# an unverifiable statement is not in a default list; what moderation removed is counted, never
# shown. Nor is the statement of a person a reader cannot see.
async def test_a_profile_never_shows_what_waits_or_was_refused(
    api: Api, persons: Persons, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    camille = await an_account(session_factory)
    shown = await contributed(session_factory, camille, persons.active, PUBLISHED.format(n=1))
    for what, visibility, level in (
        ("en-attente", Visibility.HIDDEN_PENDING, VerificationLevel.PENDING),
        ("non-verifiable", Visibility.PUBLIC, VerificationLevel.UNVERIFIABLE),
        ("masque", Visibility.HIDDEN_MODERATED, VerificationLevel.AUTO_VERIFIED),
        ("retire", Visibility.REMOVED_LEGAL, VerificationLevel.AUTO_VERIFIED),
    ):
        await contributed(
            session_factory,
            camille,
            persons.active,
            NEVER.format(what=what),
            visibility=visibility,
            level=level,
        )
    await contributed(session_factory, camille, persons.rejected, NEVER.format(what="refusee"))
    sent = Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000)
    await sent.submit(
        camille, person_id=persons.active.id, proposal=words(NEVER.format(what="soumis"))
    )
    async with api() as client:
        answer = await client.get(f"/v1/users/{HANDLE}")

    profile = answer.json()
    assert [item["statement_id"] for item in profile["statements"]] == [str(shown)]
    assert (profile["published"], profile["moderated"]) == (1, 2)
    assert "Marqueur-jamais-public" not in answer.text


# S24-A5: a handle nobody holds, a handle retired by a deletion, an import bot and an account
# without a public profile get the same answer.
async def test_unknown_retired_bot_and_private_handles_answer_the_same_404(
    api: Api, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await seed_bot_users(SqlUnitOfWork(session_factory), lambda: JOINED)
    retired = await an_account(session_factory, email="ancien@example.org", handle="ancien")
    await DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
        retired.id, by=retired.id
    )
    private = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.HUMAN,
        handle="discret",
        created_at=JOINED,
        public_profile=False,
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(private)
        await uow.commit()
    async with api() as client:
        answers = [
            await client.get(f"/v1/users/{handle}")
            for handle in ("personne-inconnue", "ancien", "bot:registry", "discret")
        ]

    bodies = []
    for answer in answers:
        assert answer.status_code == 404, answer.text
        body = answer.json()
        del body["request_id"], body["instance"]
        bodies.append(body)
    assert bodies == [bodies[0]] * 4


# S24-A5 (Q3 of the plan): once an account is deleted, what it brought stays published under its
# anonymous handle (ADR-0032, 12): its profile shows them, without the month it joined.
async def test_a_deleted_account_shows_its_anonymous_handle_without_a_date(
    api: Api, persons: Persons, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    camille = await an_account(session_factory)
    shown = await contributed(session_factory, camille, persons.active, PUBLISHED.format(n=1))
    await DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
        camille.id, by=camille.id
    )
    async with SqlUnitOfWork(session_factory) as uow:
        anonymous = await uow.users.get(camille.id)
    assert anonymous is not None
    async with api() as client:
        before = await client.get(f"/v1/users/{HANDLE}")
        after = await client.get(f"/v1/users/{anonymous.handle}")

    assert before.status_code == 404, before.text
    assert after.status_code == 200, after.text
    profile = after.json()
    assert (profile["handle"], profile["since"], profile["deleted"]) == (
        anonymous.handle,
        None,
        True,
    )
    assert [item["statement_id"] for item in profile["statements"]] == [str(shown)]
