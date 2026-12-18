# SPDX-License-Identifier: AGPL-3.0-or-later
"""A contributor proposes a person the site does not know (roadmap S24, ADR-0035): the proposal
is an ``add_person`` contribution that waits for a moderator (S25). Nothing is written about
the person before. Fictional persons only."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer
from tests.integration import test_api_contributions as contributions
from tests.integration.test_api_contributions import (
    OLDER_TERMS,
    Persons,
    contributions_of_people,
    proposal,
    rows,
)

from .conftest import Api, account_api, signed_up

pytestmark = pytest.mark.integration
persons = contributions.persons  # the fictional persons of the contributions' tests (a fixture)

PATH = "/v1/persons"
PAGE = "https://www.mairie-exemple.fr/le-conseil/la-maire"
NEW_QID = "Q987654399"


@pytest.fixture
def mailer() -> RecordingMailer:
    return RecordingMailer()


@pytest.fixture
def api(migrated_url: str, app_url: str, mailer: RecordingMailer) -> Api:
    return account_api(migrated_url, app_url, mailer)


def person(**changes: Any) -> dict[str, Any]:
    """The body of a proposed person, as the site's form sends it."""
    return {
        "name": "Paule Exemple",
        "public_role": "Maire de Village-Exemple depuis 2020.",
        "source": {"url": PAGE},
        "wikidata_qid": NEW_QID,
    } | changes


# S24-A3: a person is proposed and waits; the contributor sees the proposal among their
# contributions. No person is written: nothing about them is public before a moderator decides.
async def test_a_person_is_proposed_and_waits(
    api: Api, mailer: RecordingMailer, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        answer = await client.post(PATH, json=person(source={"url": PAGE + "?utm_source=x"}))
        listed = await client.get("/v1/contributions")
        shown = await client.get(answer.headers["Location"])

    assert answer.status_code == 201, answer.text
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-robots-tag"] == "noindex"
    body = answer.json()
    assert answer.headers["Location"] == f"/v1/contributions/{body['id']}"
    assert {key: body[key] for key in ("kind", "version", "status", "decided_at")} == {
        "kind": "add_person",
        "version": 1,
        "status": "submitted",
        "decided_at": None,
    }
    assert body["proposed_person"] == {
        "name": "Paule Exemple",
        "public_role": "Maire de Village-Exemple depuis 2020.",
        "source_url": PAGE,
        "wikidata_qid": NEW_QID,
    }
    assert listed.json()["items"] == [body]
    assert shown.json() == body
    [kept] = await contributions_of_people(session_factory)
    assert (kept.kind, kept.payload_schema_version, kept.status) == ("add_person", 1, "submitted")
    assert (
        await rows(
            session_factory,
            "SELECT id FROM person WHERE wikidata_qid = :qid OR display_name = 'Paule Exemple'",
            qid=NEW_QID,
        )
        == []
    )


# S24-A3: a person the site already shows is not proposed again: the answer names them, so the
# site leads the contributor to them. One refused or never reviewed is answered as unknown.
async def test_a_known_person_is_answered_with_its_id(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    assert persons.rejected.wikidata_qid is not None
    async with api() as client:
        await signed_up(client, mailer)
        known = await client.post(PATH, json=person(wikidata_qid=persons.active.wikidata_qid))
        rejected = await client.post(PATH, json=person(wikidata_qid=persons.rejected.wikidata_qid))

    assert known.status_code == 409, known.text
    assert known.headers["cache-control"] == "no-store"  # a refusal is no more stored
    assert known.json()["errors"] == [
        {"loc": ["body", "wikidata_qid"], "msg": "known", "type": "known"}
    ]
    assert known.json()["existing_id"] == str(persons.active.id)
    assert rejected.status_code == 201, rejected.text
    assert "existing_id" not in rejected.text
    assert len(await contributions_of_people(session_factory)) == 1


# S24-A3: a person proposal is a contribution like the others: it counts in the account's daily
# limit, is withdrawn while it waits, and is refused on its field with a fixed reason.
async def test_a_person_proposal_counts_in_the_daily_limit_and_can_be_withdrawn(
    api: Api, mailer: RecordingMailer, persons: Persons
) -> None:
    async with api(contribution_limit=2) as client:
        await signed_up(client, mailer)
        statement = await client.post("/v1/contributions", json=proposal(persons.active))
        first = await client.post(PATH, json=person())
        over = await client.post(PATH, json=person(wikidata_qid=None, name="Paul Exemple"))
        withdrawn = await client.post(f"/v1/contributions/{first.json()['id']}/withdrawal")
        refused = await client.post(PATH, json=person(source={"url": "http://10.0.0.1/maire"}))

    assert (statement.status_code, first.status_code) == (201, 201), first.text
    assert over.status_code == 429, over.text
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "withdrawn"
    assert withdrawn.json()["proposed_person"]["name"] == "Paule Exemple"
    assert refused.status_code == 429  # withdrawing one frees no room
    async with api() as client:
        await signed_up(client, mailer, email="dominique@example.org", handle="dominique")
        refused = await client.post(PATH, json=person(source={"url": "http://10.0.0.1/maire"}))
    [issue] = refused.json()["errors"]
    assert (issue["loc"], issue["type"]) == (["body", "source", "url"], "not_public")


# S24-A3: as a statement, a person is proposed by the account of the session, from the site,
# under the CGU of today.
async def test_a_person_is_proposed_from_the_site_under_the_cgu_of_today(
    api: Api,
    mailer: RecordingMailer,
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        signed_out = await client.post(PATH, json=person())
        with monkeypatch.context() as patched:
            patched.setattr("paroles.application.accounts.TERMS_VERSION", OLDER_TERMS)
            await signed_up(client, mailer, terms_version=OLDER_TERMS)
        outdated = await client.post(PATH, json=person())
        del client.headers["Origin"]
        elsewhere = await client.post(PATH, json=person())

    assert signed_out.status_code == 401, signed_out.text
    assert outdated.status_code == 409, outdated.text
    assert outdated.json()["errors"][0]["type"] == "outdated"
    assert elsewhere.status_code == 403, elsewhere.text
    assert await contributions_of_people(session_factory) == []
