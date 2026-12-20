# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calls the real Wikidata Query Service. Never runs in CI: select it with ``-m live``."""

from importlib.metadata import version
from pathlib import Path

import httpx
import pytest

from paroles.adapters.sources.registry_files import load_persons
from paroles.adapters.sources.wikidata import WikidataPersonDirectory
from paroles.settings import Settings

pytestmark = pytest.mark.live

REGISTRY = Path(__file__).resolve().parents[3] / "data" / "registry" / "persons.yaml"
UNUSED_DB_URL = "postgresql+psycopg://user:unused@127.0.0.1:1/unused"


async def test_every_registry_person_is_found_in_wikidata() -> None:
    settings = Settings(_env_file=None, database_url=UNUSED_DB_URL)
    qids = [person.qid for person in load_persons(REGISTRY)]

    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
        directory = WikidataPersonDirectory(
            client,
            user_agent=f"paroles/{version('paroles')} (+{settings.contact_url})",
            endpoint=settings.wikidata_endpoint,
        )
        found = await directory.fetch(qids)

    assert set(found) == set(qids)
    assert all(person.labels for person in found.values())
    assert all(person.affiliations for person in found.values())
    # The query really reads "instance of human" (P31 Q5): every person of the registry is one.
    assert all(person.is_human for person in found.values())
    dated = [item for person in found.values() for item in person.affiliations if item.start_date]
    # The query really returns the precision of the dates, and more than one level of it.
    assert all(item.start_precision for item in dated)
    assert len({item.start_precision for item in dated}) > 1
