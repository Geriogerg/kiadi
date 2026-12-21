# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persons with affiliations and the registry sync, against a real database."""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.wikidata import build_query
from paroles.application.registry import SyncAction, SyncReport, sync_registry
from paroles.application.seed import REGISTRY_BOT_HANDLE, seed_bot_users
from paroles.cli.main import app as cli
from paroles.domain.entities import Person, PersonAffiliation
from paroles.domain.enums import DataLayer, DatePrecision, PersonKind
from paroles.domain.ids import uuid7
from paroles.domain.registry import RegistryPerson
from paroles.ports.person_directory import (
    ROLE_PARTY_MEMBER,
    ROLE_POSITION,
    DirectoryAffiliation,
    DirectoryPerson,
)
from paroles.ports.repositories import ChangeContext
from paroles.settings import get_settings

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
A, B = "Q1000001", "Q1000002"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "wikidata" / "sparql_persons.json"
PARTY = PersonAffiliation(
    org_label="Parti Exemple",
    org_wikidata_qid="Q2000001",
    role="member",
    start_date=date(2010, 1, 1),
    start_precision=DatePrecision.YEAR,
    end_date=date(2015, 6, 30),
    end_precision=DatePrecision.DAY,
)
SEAT = PersonAffiliation(
    org_label="membre de l'Assemblée Exemple", org_wikidata_qid="Q3000001", role="position"
)
MOVEMENT = PersonAffiliation(
    org_label="Mouvement Exemple", start_date=date(2016, 4, 1), start_precision=DatePrecision.MONTH
)


@pytest.fixture
async def context(session_factory: async_sessionmaker[AsyncSession]) -> ChangeContext:
    await seed_bot_users(SqlUnitOfWork(session_factory), now=lambda: NOW)
    async with SqlUnitOfWork(session_factory) as uow:
        bot = await uow.users.get_by_handle(REGISTRY_BOT_HANDLE)
    assert bot is not None
    return ChangeContext(author_id=bot.id, reason="test")


def _person(*affiliations: PersonAffiliation) -> Person:
    return Person(
        id=uuid7(),
        display_name="Personne Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=A,
        affiliations=affiliations,
    )


def _affiliation_ids(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT id FROM person_affiliation ORDER BY id")).scalars()
        return [str(row) for row in rows]


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608 (fixed table names)


def _snapshots(engine: Engine, person_id: object) -> list[dict[str, object]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT data FROM revision WHERE entity_id = :id ORDER BY revision"),
            {"id": person_id},
        ).scalars()
        return list(rows)


# --- Repository ---------------------------------------------------------------------------------


async def test_person_is_stored_and_read_back_with_its_affiliations(
    session_factory: async_sessionmaker[AsyncSession], context: ChangeContext, engine: Engine
) -> None:
    person = _person(SEAT, PARTY, MOVEMENT)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.add(person, context)
        in_same_transaction = await uow.persons.get(person.id)
        await uow.commit()

    async with SqlUnitOfWork(session_factory) as uow:
        by_id = await uow.persons.get(person.id)
        by_qid = await uow.persons.get_by_wikidata_qid(A)

    assert in_same_transaction == by_id == by_qid == person
    assert by_id is not None
    assert set(by_id.affiliations) == {PARTY, SEAT, MOVEMENT}
    assert _count(engine, "person_affiliation") == 3
    (snapshot,) = _snapshots(engine, person.id)
    assert {
        "org_label": "Parti Exemple",
        "org_wikidata_qid": "Q2000001",
        "role": "member",
        "start_date": "2010-01-01",
        "end_date": "2015-06-30",
        "source": "wikidata",
        "start_precision": "year",
        "end_precision": "day",
    } in snapshot["affiliations"]  # type: ignore[operator]  # JSON list
    assert len(snapshot["affiliations"]) == 3  # type: ignore[arg-type]  # JSON list
    stored_party = next(item for item in by_id.affiliations if item.org_label == "Parti Exemple")
    assert (stored_party.start_display(), stored_party.end_display()) == ("2010", "2015-06-30")


def test_database_refuses_a_date_without_its_precision(engine: Engine) -> None:
    with engine.begin() as connection:
        person_id = connection.execute(
            text(
                "INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                "VALUES ('Personne Exemple', 'other', 'curated', 'Q1234567') RETURNING id"
            )
        ).scalar_one()
    statements = [
        "INSERT INTO person_affiliation (person_id, org_label, start_date) "
        "VALUES (:person, 'Parti Exemple', '2010-01-01')",
        "INSERT INTO person_affiliation (person_id, org_label, end_precision) "
        "VALUES (:person, 'Parti Exemple', 'year')",
        "INSERT INTO person_affiliation (person_id, org_label, start_date, start_precision) "
        "VALUES (:person, 'Parti Exemple', '2010-01-01', 'decade')",
    ]

    for statement in statements:
        with (
            pytest.raises(IntegrityError, match="ck_person_affiliation"),
            engine.begin() as connection,
        ):
            connection.execute(text(statement), {"person": person_id})


async def test_changing_another_field_keeps_the_affiliation_rows(
    session_factory: async_sessionmaker[AsyncSession], context: ChangeContext, engine: Engine
) -> None:
    person = _person(PARTY, SEAT)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.add(person, context)
        await uow.commit()
    rows_before = _affiliation_ids(engine)

    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.update(replace(person, display_name="Personne Renommée"), context)
        await uow.commit()

    assert _affiliation_ids(engine) == rows_before
    first, second = _snapshots(engine, person.id)
    assert second["display_name"] == "Personne Renommée"
    assert second["affiliations"] == first["affiliations"]


async def test_changing_the_affiliations_replaces_the_rows_and_writes_a_revision(
    session_factory: async_sessionmaker[AsyncSession], context: ChangeContext, engine: Engine
) -> None:
    person = _person(PARTY, SEAT)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.add(person, context)
        await uow.commit()

    async with SqlUnitOfWork(session_factory) as uow:
        updated = await uow.persons.update(replace(person, affiliations=(SEAT, MOVEMENT)), context)
        await uow.commit()
    async with SqlUnitOfWork(session_factory) as uow:
        stored = await uow.persons.get(person.id)

    assert stored == updated
    assert stored is not None
    assert set(stored.affiliations) == {SEAT, MOVEMENT}
    assert _count(engine, "person_affiliation") == 2
    first, second = _snapshots(engine, person.id)
    assert [item["org_label"] for item in first["affiliations"]] != [  # type: ignore[attr-defined]  # JSON list
        item["org_label"]
        for item in second["affiliations"]  # type: ignore[attr-defined]  # JSON list
    ]


async def test_the_same_affiliations_in_another_order_are_not_a_change(
    session_factory: async_sessionmaker[AsyncSession], context: ChangeContext, engine: Engine
) -> None:
    person = _person(PARTY, SEAT, MOVEMENT)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.add(person, context)
        await uow.commit()
    rows_before = _affiliation_ids(engine)

    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.update(replace(person, affiliations=(MOVEMENT, SEAT, PARTY)), context)
        await uow.commit()

    assert len(_snapshots(engine, person.id)) == 1
    assert _affiliation_ids(engine) == rows_before


async def test_removing_every_affiliation_empties_the_table(
    session_factory: async_sessionmaker[AsyncSession], context: ChangeContext, engine: Engine
) -> None:
    person = _person(PARTY, SEAT)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.add(person, context)
        await uow.commit()

    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.update(replace(person, affiliations=()), context)
        await uow.commit()

    assert _count(engine, "person_affiliation") == 0
    assert _snapshots(engine, person.id)[-1]["affiliations"] == []


# --- Sync ---------------------------------------------------------------------------------------


class FakeDirectory:
    def __init__(self, *persons: DirectoryPerson) -> None:
        self.persons = {person.qid: person for person in persons}

    async def fetch(self, qids: Sequence[str]) -> Mapping[str, DirectoryPerson]:
        return {qid: self.persons[qid] for qid in qids if qid in self.persons}


def _entry(qid: str, name: str) -> RegistryPerson:
    return RegistryPerson.model_validate({"qid": qid, "display_name": name, "in_mvp_scope": True})


ENTRIES = [_entry(A, "Personne Exemple"), _entry(B, "Autre Exemple")]
DIRECTORY_PARTY = DirectoryAffiliation("Q2000001", "Parti Exemple", ROLE_PARTY_MEMBER)
DIRECTORY_SEAT = DirectoryAffiliation(
    "Q3000001",
    "membre de l'Assemblée Exemple",
    ROLE_POSITION,
    start_date=date(2017, 6, 21),
    start_precision=DatePrecision.DAY,
)


def _found(qid: str, *affiliations: DirectoryAffiliation) -> DirectoryPerson:
    return DirectoryPerson(
        qid=qid,
        labels={"fr": "Nom Exemple"},
        aliases=("N. Exemple",),
        country_codes=("FR",),
        affiliations=affiliations,
        an_actor_refs=(f"PA{qid[1:]}",),
    )


async def _sync(
    factory: async_sessionmaker[AsyncSession], directory: FakeDirectory, *, dry_run: bool = False
) -> SyncReport:
    return await sync_registry(
        ENTRIES,
        directory=directory,
        uow=SqlUnitOfWork(factory),
        now=lambda: NOW,
        dry_run=dry_run,
    )


def _actions(report: SyncReport) -> list[SyncAction]:
    return [result.action for result in report.results]


@pytest.mark.usefixtures("context")
async def test_sync_creates_the_persons_then_changes_nothing(
    session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    directory = FakeDirectory(
        _found(A, DIRECTORY_PARTY, DIRECTORY_SEAT), _found(B, DIRECTORY_PARTY)
    )

    first = await _sync(session_factory, directory)
    counts = {
        table: _count(engine, table)
        for table in ("person", "person_affiliation", "revision", "contribution")
    }
    rows = _affiliation_ids(engine)
    second = await _sync(session_factory, directory)

    assert _actions(first) == [SyncAction.CREATED, SyncAction.CREATED]
    assert counts == {"person": 2, "person_affiliation": 3, "revision": 2, "contribution": 2}
    assert _actions(second) == [SyncAction.UNCHANGED, SyncAction.UNCHANGED]
    assert counts == {table: _count(engine, table) for table in counts}
    assert _affiliation_ids(engine) == rows
    with engine.connect() as connection:
        persons = connection.execute(
            text(
                "SELECT p.wikidata_qid, p.layer, p.status, p.an_actor_ref, u.handle "
                "FROM person p JOIN app_user u ON u.id = p.created_by ORDER BY p.wikidata_qid"
            )
        ).all()
        contributions = connection.execute(
            text("SELECT DISTINCT kind, status FROM contribution")
        ).all()
        revisions = connection.execute(
            text(
                "SELECT r.revision, u.handle, r.contribution_id IS NOT NULL "
                "FROM revision r JOIN app_user u ON u.id = r.author_id"
            )
        ).all()
    assert [tuple(row) for row in persons] == [
        (A, "curated", "active", "PA1000001", REGISTRY_BOT_HANDLE),
        (B, "curated", "active", "PA1000002", REGISTRY_BOT_HANDLE),
    ]
    assert [tuple(row) for row in contributions] == [("add_person", "published")]
    assert [tuple(row) for row in revisions] == [(1, REGISTRY_BOT_HANDLE, True)] * 2


@pytest.mark.usefixtures("context")
async def test_sync_writes_one_revision_for_the_person_that_changed(
    session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    await _sync(
        session_factory,
        FakeDirectory(_found(A, DIRECTORY_PARTY, DIRECTORY_SEAT), _found(B, DIRECTORY_PARTY)),
    )

    report = await _sync(
        session_factory,
        FakeDirectory(_found(A, DIRECTORY_SEAT), _found(B, DIRECTORY_PARTY)),
    )

    assert _actions(report) == [SyncAction.UPDATED, SyncAction.UNCHANGED]
    assert report.results[0].changed_fields == ("affiliations",)
    assert (report.results[0].affiliations_added, report.results[0].affiliations_removed) == (0, 1)
    assert _count(engine, "person_affiliation") == 2
    assert _count(engine, "contribution") == 3
    with engine.connect() as connection:
        revisions = connection.execute(
            text(
                "SELECT p.wikidata_qid, r.revision, r.reason FROM revision r "
                "JOIN person p ON p.id = r.entity_id ORDER BY p.wikidata_qid, r.revision"
            )
        ).all()
        target = connection.execute(
            text(
                "SELECT p.wikidata_qid FROM contribution c JOIN person p ON p.id = c.target_id "
                "WHERE c.target_type = 'person'"
            )
        ).scalars()
        assert list(target) == [A]
    assert [tuple(row) for row in revisions] == [
        (A, 1, "registry sync: new person from the curated registry"),
        (A, 2, "registry sync: update (affiliations)"),
        (B, 1, "registry sync: new person from the curated registry"),
    ]


# Third review of S25b: Wikidata moves an Assembly reference from A to B (a mistake corrected)
# while persons.yaml lists B first. The sync writes A first, so that the unique index of the
# reference holds at every write, and both are updated.
@pytest.mark.usefixtures("context")
async def test_a_reference_moved_to_an_item_listed_first_passes_the_unique_index(
    session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    await _sync(session_factory, FakeDirectory(_found(A), _found(B)))
    moved = FakeDirectory(
        replace(_found(A), an_actor_refs=()), replace(_found(B), an_actor_refs=(f"PA{A[1:]}",))
    )

    report = await sync_registry(
        list(reversed(ENTRIES)),
        directory=moved,
        uow=SqlUnitOfWork(session_factory),
        now=lambda: NOW,
    )

    assert _actions(report) == [SyncAction.UPDATED, SyncAction.UPDATED]
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT wikidata_qid, an_actor_ref FROM person ORDER BY wikidata_qid")
        ).all()
    assert [tuple(row) for row in rows] == [(A, None), (B, f"PA{A[1:]}")]


@pytest.mark.usefixtures("context")
async def test_dry_run_leaves_the_database_untouched(
    session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    report = await _sync(
        session_factory, FakeDirectory(_found(A, DIRECTORY_PARTY), _found(B)), dry_run=True
    )

    assert _actions(report) == [SyncAction.CREATED, SyncAction.CREATED]
    for table in ("person", "person_affiliation", "revision", "contribution"):
        assert _count(engine, table) == 0


@pytest.mark.usefixtures("context")
async def test_x_accounts_are_stored_and_reported(
    session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    # ADR-0034 point 15: both lists through the person repository, with a revision; a dry run
    # writes nothing. Invented handles.
    def entries(*checked: str) -> list[RegistryPerson]:
        overrides = {"x_accounts": list(checked), "x_accounts_excluded": ["homonyme_1"]}
        return [
            RegistryPerson.model_validate(
                {"qid": A, "display_name": "Personne Exemple", "in_mvp_scope": True}
                | {"overrides": overrides}
            )
        ]

    def directory(*accounts: str) -> FakeDirectory:
        return FakeDirectory(replace(_found(A), x_accounts=accounts))

    async def run(
        registry: list[RegistryPerson], found: FakeDirectory, *, dry_run: bool = False
    ) -> SyncReport:
        return await sync_registry(
            registry,
            directory=found,
            uow=SqlUnitOfWork(session_factory),
            now=lambda: NOW,
            dry_run=dry_run,
        )

    def stored() -> tuple[object, ...]:
        with engine.connect() as connection:
            return tuple(
                connection.execute(
                    text(
                        "SELECT x_accounts, x_accounts_wikidata FROM person WHERE wikidata_qid = :q"
                    ),
                    {"q": A},
                ).one()
            )

    await run(entries("compte_fictif"), directory("Homonyme_1", "ancien_compte"))
    first = stored()
    dry = await run(entries("compte_bis"), directory(), dry_run=True)
    after_dry_run = (stored(), _count(engine, "revision"))
    report = await run(entries("compte_bis"), directory())

    assert first == (["compte_fictif"], ["ancien_compte"])
    assert dry.results[0].changed_fields == ("x_accounts", "x_accounts_wikidata")
    assert after_dry_run == (first, 1)
    (result,) = report.results
    assert (result.x_accounts.added, result.x_accounts.removed) == (
        ("compte_bis",),
        ("compte_fictif",),
    )
    assert (result.x_accounts_wikidata.added, result.x_accounts_wikidata.removed) == (
        (),
        ("ancien_compte",),
    )
    assert stored() == (["compte_bis"], [])
    with engine.connect() as connection:
        person_id = connection.execute(
            text("SELECT id FROM person WHERE wikidata_qid = :q"), {"q": A}
        ).scalar_one()
        reasons = connection.execute(
            text("SELECT reason FROM revision WHERE entity_id = :id ORDER BY revision"),
            {"id": person_id},
        ).scalars()
        assert list(reasons) == [
            "registry sync: new person from the curated registry",
            "registry sync: update (x_accounts, x_accounts_wikidata)",
        ]
    snapshots = _snapshots(engine, person_id)
    assert [(item["x_accounts"], item["x_accounts_wikidata"]) for item in snapshots] == [
        (["compte_fictif"], ["ancien_compte"]),
        (["compte_bis"], []),
    ]


# --- CLI ----------------------------------------------------------------------------------------

# The three persons of the recorded Wikidata response, as data/registry/persons.yaml lists them.
RECORDED = ("Q5829", "Q12963", "Q3052772")
PERSONS_YAML = """\
persons:
  - {qid: Q5829, display_name: Jean-Luc Mélenchon, in_mvp_scope: true}
  - {qid: Q12963, display_name: François Bayrou, in_mvp_scope: true}
  - {qid: Q3052772, display_name: Emmanuel Macron, in_mvp_scope: true}
"""


def test_cli_sync_from_a_cached_response(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole command without network: the Wikidata response is already in the cache."""
    registry = tmp_path / "registry"
    cache = tmp_path / "cache" / "wikidata"
    registry.mkdir()
    cache.mkdir(parents=True)
    (registry / "persons.yaml").write_text(PERSONS_YAML, encoding="utf-8")
    key = hashlib.sha256(build_query(sorted(RECORDED)).encode()).hexdigest()[:32]
    (cache / f"{key}.json").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.delenv("PAROLES_APP_DATABASE_URL", raising=False)
    monkeypatch.setenv("PAROLES_CACHE_DIR", str(tmp_path / "cache"))
    # Without the restricted role the import refuses to run: it never falls back to the owner.
    as_owner_only = CliRunner().invoke(cli, ["registry", "sync", "--dir", str(registry)])
    assert as_owner_only.exit_code == 1
    assert "PAROLES_APP_DATABASE_URL is not set" in as_owner_only.output
    get_settings.cache_clear()
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    # Unreachable on purpose: the test fails if the command tries the network.
    monkeypatch.setenv("PAROLES_WIKIDATA_ENDPOINT", "http://127.0.0.1:1/sparql")
    runner = CliRunner()
    command = ["registry", "sync", "--dir", str(registry)]

    without_bot = runner.invoke(cli, command)
    assert runner.invoke(cli, ["admin", "seed"]).exit_code == 0
    dry = runner.invoke(cli, [*command, "--dry-run"])
    persons_after_dry_run = _count(engine, "person")
    first = runner.invoke(cli, command)
    second = runner.invoke(cli, command)

    assert without_bot.exit_code == 1
    assert "paroles admin seed" in without_bot.output
    assert dry.exit_code == 0, dry.output
    assert "Dry run: nothing is written." in dry.output
    assert "Summary: 3 created, 0 updated, 0 unchanged, 0 not_found" in dry.output
    assert persons_after_dry_run == 0
    assert first.exit_code == 0, first.output
    assert "created    Q5829" in first.output
    assert "François Bayrou (21 affiliations)" in first.output
    assert "Summary: 3 created, 0 updated, 0 unchanged, 0 not_found" in first.output
    assert second.exit_code == 0, second.output
    assert "Summary: 0 created, 0 updated, 3 unchanged, 0 not_found" in second.output
    assert _count(engine, "person") == 3
    assert _count(engine, "person_affiliation") == 13 + 21 + 8
    assert _count(engine, "revision") == 3
    with engine.connect() as connection:
        refs = connection.execute(
            text("SELECT wikidata_qid, an_actor_ref FROM person ORDER BY an_actor_ref, 1")
        ).all()
        precisions = connection.execute(
            text("SELECT DISTINCT start_precision FROM person_affiliation ORDER BY 1")
        ).scalars()
        # A date known to the year is stored as 1 January and marked as such.
        days_kept_beyond_the_year = connection.execute(
            text(
                "SELECT count(*) FROM person_affiliation WHERE start_precision = 'year' "
                "AND to_char(start_date, 'MM-DD') <> '01-01'"
            )
        ).scalar_one()
        assert list(precisions) == ["day", "month", "year", None]
    # One reference in Wikidata: kept. Two: ambiguous, none is kept. None: nothing to keep.
    assert [tuple(row) for row in refs] == [
        ("Q5829", "PA2150"),
        ("Q12963", None),
        ("Q3052772", None),
    ]
    assert days_kept_beyond_the_year == 0
