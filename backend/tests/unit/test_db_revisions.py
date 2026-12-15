# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from paroles.adapters.db.revisions import snapshot
from paroles.adapters.db.roles import app_role_password
from paroles.adapters.db.session import create_engine
from paroles.domain.entities import Contribution, Person, PersonAffiliation
from paroles.domain.enums import ContributionKind, DataLayer, DatePrecision, PersonKind
from paroles.domain.errors import ConfigurationError
from paroles.domain.ids import uuid7
from paroles.settings import Settings

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
OWNER_URL = "postgresql+psycopg://owner:unused@127.0.0.1:1/db"
APP_URL = "postgresql+psycopg://paroles_app:unused@127.0.0.1:1/db"


def test_snapshot_holds_every_field_as_json_data() -> None:
    person = Person(
        id=uuid7(),
        display_name="Personne Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid="Q1234567",
        search_aliases=("P. Exemple",),
        match_aliases=("Exemple (P.)",),
        created_by=uuid7(),
    )

    data = snapshot(person)

    assert set(data) == set(Person.__dataclass_fields__)
    assert data["id"] == str(person.id)
    assert data["created_by"] == str(person.created_by)
    assert data["kind"] == "politician"
    assert data["search_aliases"] == ["P. Exemple"]
    assert data["match_aliases"] == ["Exemple (P.)"]
    assert json.loads(json.dumps(data)) == data


def test_snapshot_converts_dates_and_nested_data() -> None:
    contribution = Contribution(
        id=uuid7(),
        contributor_id=uuid7(),
        kind=ContributionKind.ADD_SOURCE,
        payload={"url": "https://exemple.example/a", "tags": ("a", "b"), "nested": {"n": 1}},
        created_at=NOW,
    )

    data = snapshot(contribution)

    assert data["created_at"] == "2026-12-01T12:00:00+00:00"
    assert data["payload"] == {
        "url": "https://exemple.example/a",
        "tags": ["a", "b"],
        "nested": {"n": 1},
    }
    assert json.loads(json.dumps(data)) == data


@pytest.mark.parametrize("value", ["text", 3, Person])
def test_snapshot_refuses_what_is_not_an_entity(value: object) -> None:
    with pytest.raises(TypeError, match="cannot snapshot"):
        snapshot(value)


def _user(engine: AsyncEngine) -> str | None:
    return engine.url.username


def test_engine_uses_the_restricted_role_when_configured() -> None:
    settings = Settings(_env_file=None, database_url=OWNER_URL, app_database_url=APP_URL)

    assert _user(create_engine(settings)) == "paroles_app"
    assert _user(create_engine(settings, privileged=True)) == "owner"


def test_engine_never_falls_back_to_the_owner_url() -> None:
    settings = Settings(_env_file=None, database_url=OWNER_URL)

    with pytest.raises(ConfigurationError, match="PAROLES_APP_DATABASE_URL is not set") as caught:
        create_engine(settings)

    assert "unused" not in str(caught.value)
    assert _user(create_engine(settings, privileged=True)) == "owner"
    assert "unused" not in repr(settings)


# S17: the API, the worker and the daily jobs never hold the owner's password; only the
# migrations, the seed and enable-app-role do (docker-compose.prod.yml).
def test_an_application_without_the_owner_url_runs_and_a_privileged_engine_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PAROLES_DATABASE_URL", raising=False)
    settings = Settings(_env_file=None, app_database_url=APP_URL)

    assert _user(create_engine(settings)) == "paroles_app"
    with pytest.raises(ConfigurationError, match="PAROLES_DATABASE_URL is not set") as caught:
        create_engine(settings, privileged=True)
    assert "unused" not in str(caught.value)


# R15: the owner's URL in PAROLES_APP_DATABASE_URL would silently drop the protection of the
# history and the narrow rights of the purge.
def test_the_application_refuses_an_owner_url() -> None:
    settings = Settings(_env_file=None, database_url=OWNER_URL, app_database_url=OWNER_URL)

    with pytest.raises(ConfigurationError, match="paroles_app") as caught:
        create_engine(settings)

    assert "unused" not in str(caught.value)
    assert _user(create_engine(settings, privileged=True)) == "owner"


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("postgresql+psycopg://owner:secret-value@127.0.0.1:1/db", "must connect as the role"),
        ("postgresql+psycopg://paroles_app@127.0.0.1:1/db", "has no password"),
        ("not a url secret-value", "is not a database URL"),
    ],
)
def test_app_role_password_refuses_a_wrong_url_without_showing_it(url: str, message: str) -> None:
    with pytest.raises(ConfigurationError, match=message) as caught:
        app_role_password(url)

    assert "secret-value" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_app_role_password_reads_an_encoded_password() -> None:
    url = "postgresql+psycopg://paroles_app:p%40ss%2Fword@127.0.0.1:1/db"

    assert app_role_password(url) == "p@ss/word"


def test_snapshot_refuses_a_field_type_it_does_not_know() -> None:
    @dataclass(frozen=True)
    class Odd:
        tags: frozenset[str]

    with pytest.raises(TypeError, match="frozenset"):
        snapshot(Odd(tags=frozenset({"a"})))


def test_snapshot_holds_the_affiliations_of_a_person() -> None:
    person = Person(
        id=uuid7(),
        display_name="Personne Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid="Q1234567",
        affiliations=(
            PersonAffiliation(
                org_label="Parti Exemple",
                org_wikidata_qid="Q2000001",
                role="member",
                start_date=date(2010, 6, 15),
                start_precision=DatePrecision.YEAR,
            ),
        ),
    )

    data = snapshot(person)

    assert data["affiliations"] == [
        {
            "org_label": "Parti Exemple",
            "org_wikidata_qid": "Q2000001",
            "role": "member",
            "start_date": "2010-01-01",
            "end_date": None,
            "source": "wikidata",
            "start_precision": "year",
            "end_precision": None,
        }
    ]
    assert json.loads(json.dumps(data)) == data
