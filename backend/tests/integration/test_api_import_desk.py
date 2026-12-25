# SPDX-License-Identifier: AGPL-3.0-or-later
"""The entries of an import on the site (roadmap S35b, ADR-0041): a moderator lists those that
wait, reads one and decides it. The routes' guards are checked with every other route of
moderation (``test_api_moderation``). Invented words of a fictional person."""

from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.application.import_statements import ImportStatements

from .test_api_moderation import (
    IMPORTS,
    NOBODY,
    QUEUE,
    REJECTION,
    Api,
    a_moderator,
    api,
    as_moderator,
    mailer,
    site,
)
from .test_import_statements import UNKNOWN, entry, importer, numbered

__all__ = ["api", "importer", "mailer", "site"]  # the fixtures, used by name

pytestmark = pytest.mark.integration

CORRECTED = "Texte corrigé à la source, inventé pour le test."
BOTH = ["read_at_source", "persons_words"]


async def two_that_wait(importer: ImportStatements) -> None:
    """A new statement, then the correction of a public one, both held."""
    other = {"source": UNKNOWN | {"external_id": "CR-43"}}
    await importer.run(numbered(entry(**other), entry()), contributor_handle="bot:an")
    await importer.run(
        numbered(entry(text=CORRECTED, source=UNKNOWN | {"title": "Titre corrigé"})),
        contributor_handle="bot:an",
    )


async def test_a_moderator_lists_the_entries_of_the_imports_that_wait(
    api: Api,
    mailer: RecordingMailer,
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await two_that_wait(importer)
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        counted = await client.get(QUEUE)
        listed = await client.get(IMPORTS)
        first = await client.get(IMPORTS, params={"limit": 1})
        rest = await client.get(IMPORTS, params={"cursor": first.json()["next_cursor"]})
        bad_cursor = await client.get(IMPORTS, params={"cursor": "x"})

    assert counted.json()["held_imports"] == 2
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [
        (item["kind"], item["held_for"], item["bot_handle"], item["person"]["name"], item["text"])
        for item in items
    ] == [
        ("new_statement", "publisher_unknown", "bot:an", "Personne Exemple", entry().text),
        ("correction", "publisher_unknown", "bot:an", "Personne Exemple", CORRECTED),
    ]
    assert listed.json()["next_cursor"] is None
    assert [item["id"] for item in rest.json()["items"]] == [items[1]["id"]]
    assert bad_cursor.status_code == 422


async def test_a_moderator_reads_and_decides_the_entries_of_an_import(
    api: Api,
    mailer: RecordingMailer,
    importer: ImportStatements,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await two_that_wait(importer)
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        listed = await client.get(IMPORTS)
        new, correction = (item["id"] for item in listed.json()["items"])
        sheet = await client.get(f"{IMPORTS}/{correction}")
        approval = REJECTION | {"seen": sheet.json()["seen"], "attestations": BOTH}
        path = f"{IMPORTS}/{correction}/approval"
        unattested = await client.post(path, json=approval | {"attestations": []})
        stale = await client.post(path, json=approval | {"seen": "0" * 64})
        malformed = await client.post(path, json=approval | {"seen": "x"})
        approved = await client.post(path, json=approval)
        assert approved.status_code == 200, approved.text
        again = await client.post(path, json=approval)
        blank = await client.post(f"{IMPORTS}/{new}/rejection", json=REJECTION | {"facts": " "})
        refused = await client.post(f"{IMPORTS}/{new}/rejection", json=REJECTION)
        decided = await client.get(f"{IMPORTS}/{new}")
        public = await client.get(f"/v1/statements/{approved.json()['statement_id']}")
        never = await client.get(f"/v1/statements/{refused.json()['statement_id']}")
        after = (await client.get(QUEUE)).json()["held_imports"]
        unknown = await client.get(f"{IMPORTS}/{NOBODY}")

    assert sheet.status_code == 200, sheet.text
    read = sheet.json()
    assert (read["status"], read["kind"], read["hidden"]) == (
        "awaiting_review",
        "correction",
        False,
    )
    assert read["changed"] == ["text", "source_title", "source_publisher"]
    assert (read["before"]["text"], read["after"]["text"]) == (entry().text, CORRECTED)
    assert (read["before"]["source_publisher"], read["after"]["source_publisher"]) == (
        "Éditeur Exemple",
        None,
    )
    assert (read["after"]["spoken_at"], read["after"]["source_published_at"]) == (
        "2026-11-26",
        "2026-11",
    )
    assert (read["shared_by"], read["refusal"], sorted(read["needs"])) == (1, None, sorted(BOTH))

    assert unattested.status_code == 422
    assert (stale.status_code, malformed.status_code, again.status_code) == (409, 422, 409)
    assert (approved.json()["status"], approved.json()["contribution_id"]) == (
        "published",
        correction,
    )
    assert public.json()["text"] == CORRECTED
    assert blank.status_code == 422
    assert (refused.status_code, refused.json()["status"]) == (200, "rejected")
    assert never.status_code == 404
    assert decided.json()["status"] == "rejected"
    assert [UUID(each["id"]) for each in decided.json()["decisions"]] == [
        UUID(refused.json()["decision_id"])
    ]
    assert unknown.status_code == 404
    assert after == 0
