# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles import` and `paroles export` end to end. Fictional person and publisher only."""

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.cli.main import app as cli

pytestmark = pytest.mark.integration

PUBLISHERS_YAML = """\
publishers:
  - domain: exemple.example
    name: Éditeur Exemple
    kind: parliament
    trust_tier: official
    license: etalab-2.0
"""


def entry(
    qid: str = "Q123456789", record: str = "1", text_: str = "Texte inventé."
) -> dict[str, Any]:
    return {
        "format": "paroles.statement/1",
        "person": {"wikidata_qid": qid},
        "text": text_,
        "language": "fr",
        "spoken_at": "2026-11",
        "source": {
            "url": "https://exemple.example/compte-rendu/42",
            "kind": "parliament_record",
            "external_id": "CR-42",
            "publisher_domain": "exemple.example",
            "license": "etalab-2.0",
        },
        "attribution": {"method": "metadata"},
        "provenance": {
            "adapter": "an-syceron",
            "adapter_version": "1",
            "source_record_id": record,
            "retrieved_at": "2026-12-02T10:00:00+00:00",
        },
    }


def write(path: Path, *entries: dict[str, Any]) -> Path:
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in entries), encoding="utf-8"
    )
    return path


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608


def test_import_then_export(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(PUBLISHERS_YAML, encoding="utf-8")
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    monkeypatch.setenv("PAROLES_REGISTRY_DIR", str(registry))
    runner = CliRunner()
    assert runner.invoke(cli, ["admin", "seed"]).exit_code == 0
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                "VALUES ('Personne Exemple', 'politician', 'curated', 'Q123456789')"
            )
        )
    entries = write(tmp_path / "entries.jsonl", entry(), entry(record="2", text_="Autre texte."))
    unknown = write(tmp_path / "unknown.jsonl", entry(qid="Q111111111"))
    out = tmp_path / "export.jsonl"

    dry = runner.invoke(cli, ["import", str(entries), "--as", "bot:an", "--dry-run"])
    statements_after_dry_run = _count(engine, "statement")
    refused = runner.invoke(cli, ["import", str(unknown), "--as", "bot:an"])
    first = runner.invoke(cli, ["import", str(entries), "--as", "bot:an"])
    second = runner.invoke(cli, ["import", str(entries), "--as", "bot:an"])
    exported = runner.invoke(cli, ["export", "--out", str(out)])

    assert dry.exit_code == 0, dry.output
    assert "2 entries are valid; nothing was written (--dry-run)." in dry.output
    assert statements_after_dry_run == 0
    assert refused.exit_code == 1
    assert "line 1, field person.wikidata_qid" in refused.output
    assert first.exit_code == 0, first.output
    assert first.output == (
        "2 entries: 2 created, 0 unchanged, 0 revised, 0 held for review, 0 rejected,"
        " 0 withheld (removed for a legal reason, or contributed)\n"
    )
    assert "2 entries: 0 created, 2 unchanged" in second.output
    assert exported.exit_code == 0, exported.output
    assert "2 statements exported" in exported.output
    assert out.read_text(encoding="utf-8") == entries.read_text(encoding="utf-8")


# S06: catch-up segmentation
def test_segment_cuts_the_statements_imported_before_segmentation(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(PUBLISHERS_YAML, encoding="utf-8")
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    monkeypatch.setenv("PAROLES_REGISTRY_DIR", str(registry))
    runner = CliRunner()
    assert runner.invoke(cli, ["admin", "seed"]).exit_code == 0
    _add_person(engine, "Q123456789", None)
    entries = write(tmp_path / "entries.jsonl", entry(), entry(record="2", text_="Autre texte."))
    assert runner.invoke(cli, ["import", str(entries), "--as", "bot:an"]).exit_code == 0
    with engine.begin() as connection:  # as if imported before S06
        connection.execute(text("DELETE FROM passage"))

    first = runner.invoke(cli, ["segment"])
    second = runner.invoke(cli, ["segment"])

    assert first.exit_code == 0, first.output
    assert "2 statements cut into 2 passages" in first.output
    assert _count(engine, "passage") == 2
    assert second.exit_code == 0, second.output
    assert "0 statements cut into 0 passages" in second.output


# --- S04: the Assemblée adapter --------------------------------------------------------------

AN_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "an"
AN_PUBLISHERS_YAML = """\
publishers:
  - domain: assemblee-nationale.fr
    name: Assemblée nationale
    kind: parliament
    trust_tier: official
    allowlisted_for_av: true
    license: etalab-2.0
"""


def _add_person(
    engine: Engine,
    qid: str,
    actor_ref: str | None,
    status: str = "active",
    name: str = "Personne Exemple",
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO person "
                "(display_name, kind, layer, wikidata_qid, an_actor_ref, status) "
                "VALUES (:name, 'politician', 'curated', :qid, :ref, :status)"
            ),
            {"qid": qid, "ref": actor_ref, "status": status, "name": name},
        )


# 14
async def test_actor_refs_map_active_persons_only(
    engine: Engine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    _add_person(engine, "Q100000001", "PA000001", name="Alice Exemple")
    _add_person(engine, "Q100000002", "PA000002", status="proposed")
    _add_person(engine, "Q100000003", None)

    async with SqlUnitOfWork(session_factory) as uow:
        speakers = await uow.persons.by_actor_ref()

    assert list(speakers) == ["PA000001"]
    # The adapter checks the record's name against the person's attribution names (R09).
    assert speakers["PA000001"].wikidata_qid == "Q100000001"
    assert speakers["PA000001"].attribution_names() == ("Alice Exemple",)


# 15
def test_adapt_an_then_import_twice(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(AN_PUBLISHERS_YAML, encoding="utf-8")
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    monkeypatch.setenv("PAROLES_REGISTRY_DIR", str(registry))
    runner = CliRunner()
    assert runner.invoke(cli, ["admin", "seed"]).exit_code == 0
    _add_person(engine, "Q100000001", "PA000001", name="Alice Exemple")
    _add_person(engine, "Q100000002", "PA000002", name="Bruno Exemple")
    archive = tmp_path / "syseron.xml.zip"
    with zipfile.ZipFile(archive, "w") as written:
        for fixture in sorted(AN_FIXTURES.glob("*.xml")):
            written.write(fixture, arcname=f"xml/compteRendu/{fixture.name}")
    out = tmp_path / "seed" / "an-17.jsonl"

    adapted = runner.invoke(
        cli,
        [
            "adapt",
            "an",
            "--zip",
            str(archive),
            "--out",
            str(out),
            "--retrieved-at",
            "2026-12-02T10:00:00+00:00",
        ],
    )
    first = runner.invoke(cli, ["import", str(out), "--as", "bot:an"])
    second = runner.invoke(cli, ["import", str(out), "--as", "bot:an"])

    assert adapted.exit_code == 0, adapted.output
    assert "3 sittings, 8 statements written to" in adapted.output
    assert "Q100000001: 4" in adapted.output
    assert "Speakers not in the registry: 1 (1 statements skipped)" in adapted.output
    assert "Speaker names not those of the registry: 0 (0 statements skipped)" in adapted.output
    assert len(out.read_text(encoding="utf-8").splitlines()) == 8
    assert first.exit_code == 0, first.output
    assert "8 entries: 8 created" in first.output
    assert "8 entries: 0 created, 8 unchanged" in second.output
    assert _count(engine, "statement") == 8


# S35: the archives of three legislatures. The 16th's holds a sitting of 2021 filed under its own
# number, which the 15th's holds under its true one: its words are imported once.
def test_adapt_three_legislatures_then_import_twice_creates_no_duplicate(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(AN_PUBLISHERS_YAML, encoding="utf-8")
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    monkeypatch.setenv("PAROLES_REGISTRY_DIR", str(registry))
    runner = CliRunner()
    assert runner.invoke(cli, ["admin", "seed"]).exit_code == 0
    _add_person(engine, "Q100000001", "PA000001", name="Alice Exemple")
    _add_person(engine, "Q100000002", "PA000002", name="Bruno Exemple")

    adapted: dict[str, str] = {}
    for legislature, folder in (("17", "."), ("16", "16"), ("15", "15")):
        archive = tmp_path / legislature / "syseron.xml.zip"
        archive.parent.mkdir()
        with zipfile.ZipFile(archive, "w") as written:
            for fixture in sorted((AN_FIXTURES / folder).glob("*.xml")):
                written.write(fixture, arcname=f"xml/compteRendu/{fixture.name}")
        out = tmp_path / f"an-{legislature}.jsonl"
        result = runner.invoke(cli, ["adapt", "an", "--zip", str(archive), "--out", str(out)])
        assert result.exit_code == 0, result.output
        adapted[legislature] = result.output
    imports = [
        runner.invoke(cli, ["import", str(tmp_path / f"an-{legislature}.jsonl"), "--as", "bot:an"])
        for legislature in ("17", "16", "15", "17", "16", "15")
    ]

    assert "2 sittings, 2 statements written to" in adapted["16"]
    assert "Sittings dated outside their legislature: 1 (CRSANR5L16S2021O1N999)" in adapted["16"]
    assert "2 sittings, 4 statements written to" in adapted["15"]
    assert "Sittings dated outside their legislature: 0" in adapted["15"]
    assert all(result.exit_code == 0 for result in imports), [r.output for r in imports]
    assert "8 entries: 8 created" in imports[0].output
    assert "2 entries: 2 created" in imports[1].output
    assert "4 entries: 4 created" in imports[2].output
    assert "8 entries: 0 created, 8 unchanged" in imports[3].output
    assert "2 entries: 0 created, 2 unchanged" in imports[4].output
    assert "4 entries: 0 created, 4 unchanged" in imports[5].output
    assert _count(engine, "statement") == 14
    with engine.connect() as connection:
        misfiled = connection.execute(
            text(
                "SELECT s.canonical_url FROM statement st JOIN source s ON s.id = st.source_id"
                " WHERE st.text LIKE '%rangés par erreur dans la seizième.'"
            )
        ).scalars()
        assert list(misfiled) == [
            "https://www.assemblee-nationale.fr/dyn/15/comptes-rendus/seance/CRSANR5L15S2021O1N999"
        ]


# R09 (review m-07)
def test_adapt_an_reports_the_names_that_do_not_match(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    # A wrong ID in the directory: the sitting names PA000003 "M. Denis Horsregistre".
    _add_person(engine, "Q100000003", "PA000003", name="Chloé Exemple")
    archive = tmp_path / "syseron.xml.zip"
    with zipfile.ZipFile(archive, "w") as written:
        fixture = AN_FIXTURES / "CRSANR5L17S9999O1N001.xml"
        written.write(fixture, arcname=f"xml/compteRendu/{fixture.name}")
    out = tmp_path / "an.jsonl"

    adapted = CliRunner().invoke(cli, ["adapt", "an", "--zip", str(archive), "--out", str(out)])

    assert adapted.exit_code == 0, adapted.output
    assert "1 sittings, 0 statements written to" in adapted.output
    assert "Speaker names not those of the registry: 1 (1 statements skipped)" in adapted.output
    assert "  PA000003 named 'M. Denis Horsregistre (EX)': 1" in adapted.output


# --- S37b: the example adapter, route A of ADR-0031 end to end -------------------------------

EXEMPLE_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "exemple" / "debats.csv"
EXEMPLE_PUBLISHERS_YAML = """\
publishers:
  - domain: exemple.example
    name: Assemblée d'Exemple
    kind: parliament
    trust_tier: official
    license: etalab-2.0
"""


def test_adapt_exemple_then_import_as_its_bot_twice(
    engine: Engine,
    migrated_url: str,
    app_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(EXEMPLE_PUBLISHERS_YAML, encoding="utf-8")
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    monkeypatch.setenv("PAROLES_REGISTRY_DIR", str(registry))
    runner = CliRunner()
    assert runner.invoke(cli, ["admin", "add-bot", "bot:exemple"]).exit_code == 0
    _add_person(engine, "Q100000001", None, name="Alice Exemple")
    _add_person(engine, "Q100000002", None, name="Bruno Exemple")
    # In the database, but not active: the adapter never gives him words.
    _add_person(engine, "Q100000009", None, status="proposed", name="Denis Horsregistre")
    out = tmp_path / "seed" / "exemple.jsonl"

    adapted = runner.invoke(
        cli,
        [
            "adapt",
            "exemple",
            "--csv",
            str(EXEMPLE_FIXTURE),
            "--out",
            str(out),
            "--retrieved-at",
            "2026-12-23T09:00:00+00:00",
        ],
    )
    first = runner.invoke(cli, ["import", str(out), "--as", "bot:exemple"])
    second = runner.invoke(cli, ["import", str(out), "--as", "bot:exemple"])

    assert adapted.exit_code == 0, adapted.output
    assert "8 rows, 4 statements written to" in adapted.output
    assert "  Q100000001: 2" in adapted.output
    assert "  Q100000002: 2" in adapted.output
    assert "Speakers not in the registry: 1 (1 statements skipped)" in adapted.output
    assert "Speaker names not those of the registry: 1 (1 statements skipped)" in adapted.output
    assert "  Q100000002 named 'Mme Chloé Autre': 1" in adapted.output
    assert "Empty texts: 1" in adapted.output
    assert "Rows that make no valid entry: 1 (lines 10)" in adapted.output
    assert first.exit_code == 0, first.output
    assert "4 entries: 4 created" in first.output
    assert "4 entries: 0 created, 4 unchanged" in second.output
    with engine.connect() as connection:
        written = connection.execute(
            text(
                "SELECT u.handle, s.layer, s.visibility, s.verification_level,"
                " bool_and(p.is_searchable) AS searchable"
                " FROM statement s JOIN app_user u ON u.id = s.contributor_id"
                " JOIN passage p ON p.statement_id = s.id"
                " GROUP BY s.id, u.handle, s.layer, s.visibility, s.verification_level"
            )
        ).all()
    assert len(written) == 4
    # Published under the source's bot, at the level of its publisher in the registry.
    assert {tuple(row) for row in written} == {
        ("bot:exemple", "curated", "public", "official", True)
    }
