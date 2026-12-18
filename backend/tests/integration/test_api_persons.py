# SPDX-License-Identifier: AGPL-3.0-or-later
"""The persons API (roadmap R04): find a person by name or alias, read their card.

Fictional persons, written as the application role. A search alias helps find a person and is
never shown as a name; dates show only their known parts.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.domain.entities import AppUser, Person, PersonAffiliation
from paroles.domain.enums import DataLayer, DatePrecision, PersonKind, PersonStatus, UserKind
from paroles.domain.ids import PersonId, uuid7
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

pytestmark = pytest.mark.integration

Api = Callable[[], Any]
AddPersons = Callable[..., Awaitable[None]]


def person(name: str, qid: str | None, **fields: Any) -> Person:
    return Person(
        id=PersonId(uuid7()),
        display_name=name,
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=qid,
        **fields,
    )


ELODIE = person(
    "Élodie Fictive",
    "Q900001",
    affiliations=(
        PersonAffiliation(
            org_label="Ancien Parti Fictif",
            org_wikidata_qid="Q900103",
            role="member",
            start_date=date(2010, 1, 1),
            start_precision=DatePrecision.YEAR,
            end_date=date(2015, 1, 1),
            end_precision=DatePrecision.YEAR,
        ),
        PersonAffiliation(
            org_label="Parti Fictif",
            org_wikidata_qid="Q900101",
            role="member",
            start_date=date(2016, 1, 1),
            start_precision=DatePrecision.YEAR,
        ),
        PersonAffiliation(
            org_label="Députée fictive",
            org_wikidata_qid="Q900102",
            role="position",
            start_date=date(2017, 6, 1),
            start_precision=DatePrecision.MONTH,
            end_date=date(2019, 4, 1),
            end_precision=DatePrecision.MONTH,
        ),
    ),
)
# Found through a nickname of an external directory only: never shown as a name.
MARC = person("Marc Durand", "Q900002", search_aliases=("Le Fictionnaire",))
ANNE = person("Anne Superfictive", "Q900003")
# Waiting for review (no Wikidata QID yet), and refused: never listed, never read.
PROPOSED = person("Élise Fictive", None, status=PersonStatus.PROPOSED)
REJECTED = person("Émile Fictive", "Q900004", status=PersonStatus.REJECTED)


@pytest.fixture
def api(migrated_url: str, app_url: str) -> Api:
    @asynccontextmanager
    async def open_api() -> AsyncIterator[httpx.AsyncClient]:
        settings = Settings(
            _env_file=None, env="test", database_url=migrated_url, app_database_url=app_url
        )
        app = create_app(settings)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return open_api


@pytest.fixture
async def add_persons(uow_factory: Callable[[], SqlUnitOfWork]) -> AddPersons:
    """``await add_persons(*persons)``: written by one bot, as the application role."""
    author = AppUser(
        id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=datetime.now(UTC)
    )
    context = ChangeContext(author_id=author.id, reason="test")
    async with uow_factory() as uow:
        await uow.users.add(author)
        await uow.commit()

    async def add(*persons: Person) -> None:
        async with uow_factory() as uow:
            for item in persons:
                await uow.persons.add(item, context)
            await uow.commit()

    return add


@pytest.fixture
async def directory(add_persons: AddPersons) -> None:
    await add_persons(ELODIE, MARC, ANNE)


async def names(api: Api, query: str) -> list[str]:
    async with api() as client:
        response = await client.get("/v1/persons", params={"q": query})
    assert response.status_code == 200, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    return [item["display_name"] for item in response.json()["persons"]]


async def test_persons_are_found_by_name_and_alias(api: Api, directory: None) -> None:
    # A word of the name starts with the query, then a word of an alias, then anywhere.
    assert await names(api, "fict") == ["Élodie Fictive", "Marc Durand", "Anne Superfictive"]
    assert await names(api, "ELODIE") == ["Élodie Fictive"]  # case and accents ignored
    assert await names(api, "le fictionn") == ["Marc Durand"]
    assert await names(api, "personne") == []


async def test_at_most_twenty_persons_are_listed(api: Api, add_persons: AddPersons) -> None:
    await add_persons(*(person(f"Fictif Numéro {n:02d}", f"Q91{n:04d}") for n in range(25)))

    found = await names(api, "fictif")

    assert found == [f"Fictif Numéro {n:02d}" for n in range(20)]


@pytest.mark.parametrize("query", ["a", "  ", "x" * 101])
async def test_a_query_too_short_or_too_long_is_422(api: Api, query: str) -> None:
    async with api() as client:
        response = await client.get("/v1/persons", params={"q": query})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"


async def test_an_alias_is_never_returned_as_a_name(api: Api, directory: None) -> None:
    async with api() as client:
        response = await client.get("/v1/persons", params={"q": "fictionnaire"})

    assert [item["display_name"] for item in response.json()["persons"]] == ["Marc Durand"]
    assert "Fictionnaire" not in response.text


async def test_only_active_persons_are_listed(
    api: Api, directory: None, add_persons: AddPersons
) -> None:
    await add_persons(PROPOSED, REJECTED)

    assert await names(api, "fict") == ["Élodie Fictive", "Marc Durand", "Anne Superfictive"]
    assert await names(api, "lise fict") == []


async def test_a_person_is_read_by_id(api: Api, directory: None) -> None:
    async with api() as client:
        response = await client.get(f"/v1/persons/{ELODIE.id}")

    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex"
    party = {
        "label": "Parti Fictif",
        "wikidata_qid": "Q900101",
        "role": "member",
        "start": "2016",  # known to the year: never shown as a day
        "end": None,
    }
    body = response.json()
    assert body["id"] == str(ELODIE.id)
    assert body["display_name"] == "Élodie Fictive"
    assert body["wikidata_qid"] == "Q900001"
    assert body["party"] == party  # the current party, not the one left in 2015
    assert {(item["label"], item["start"], item["end"]) for item in body["affiliations"]} == {
        ("Ancien Parti Fictif", "2010", "2015"),
        ("Parti Fictif", "2016", None),
        ("Députée fictive", "2017-06", "2019-04"),
    }


# S21-E11 (ADR-0034 point 15): the card lists the person's accounts on X, those the maintainer
# checked first, then those only Wikidata gives, marked as such (a tweet of theirs waits for a
# moderator); an account in both lists is shown once, as checked. Invented handles.
async def test_the_profile_lists_the_x_accounts(api: Api, add_persons: AddPersons) -> None:
    tweeting = person(
        "Camille Fictive",
        "Q900005",
        x_accounts=("Compte_Fictif",),
        x_accounts_wikidata=("compte_fictif", "ancien_compte"),
    )
    await add_persons(tweeting, ANNE)
    async with api() as client:
        found = await client.get(f"/v1/persons/{tweeting.id}")
        without = await client.get(f"/v1/persons/{ANNE.id}")

    assert found.status_code == 200, found.text
    assert found.json()["x_accounts"] == [
        {"handle": "Compte_Fictif", "checked": True},
        {"handle": "ancien_compte", "checked": False},
    ]
    assert without.json()["x_accounts"] == []


async def test_an_unknown_person_is_404(api: Api, directory: None, add_persons: AddPersons) -> None:
    await add_persons(PROPOSED, REJECTED)
    async with api() as client:
        missing = [
            await client.get(f"/v1/persons/{person_id}")
            for person_id in (uuid4(), PROPOSED.id, REJECTED.id)
        ]
        malformed = await client.get("/v1/persons/pas-un-uuid")

    assert [response.status_code for response in missing] == [404, 404, 404]
    for response in missing:
        assert response.headers["content-type"] == "application/problem+json"
        assert "Fictive" not in response.text
    assert malformed.status_code == 422


# Schema review of R04: a NUL byte reached PostgreSQL, which refuses it (500). Like a hypothesis,
# a query with a character nobody sees is refused.
@pytest.mark.parametrize("char", ["\x00", "\u200b"])
async def test_a_query_with_hidden_characters_is_422(api: Api, char: str) -> None:
    async with api() as client:
        response = await client.get("/v1/persons", params={"q": f"fict{char}ive"})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
