# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles import` and `paroles export` end to end. Fictional person and publisher only."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from typer.testing import CliRunner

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
    assert "2 entries: 2 created, 0 unchanged, 0 revised, 0 held for review" in first.output
    assert "2 entries: 0 created, 2 unchanged" in second.output
    assert exported.exit_code == 0, exported.output
    assert "2 statements exported" in exported.output
    assert out.read_text(encoding="utf-8") == entries.read_text(encoding="utf-8")
