# SPDX-License-Identifier: AGPL-3.0-or-later
from importlib.metadata import version
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paroles.cli.main import app


def test_version_command_prints_package_version() -> None:
    result = CliRunner().invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == version("paroles")


def test_worker_placeholder_logs_alive(monkeypatch) -> None:
    monkeypatch.setenv(
        "PAROLES_DATABASE_URL", "postgresql+psycopg://user:unused@localhost:1/unused"
    )

    result = CliRunner().invoke(app, ["worker-placeholder", "--interval", "0", "--max-ticks", "2"])

    assert result.exit_code == 0
    assert result.stdout.count("worker alive") == 2


VALID_PERSONS = """\
persons:
  - {qid: Q1, display_name: Personne A, family: radical_left, in_mvp_scope: true}
  - {qid: Q2, display_name: Personne B, family: left_green, in_mvp_scope: true}
  - {qid: Q3, display_name: Personne C, family: center, in_mvp_scope: true}
  - {qid: Q4, display_name: Personne D, family: right, in_mvp_scope: true}
  - {qid: Q5, display_name: Personne E, family: far_right, in_mvp_scope: true}
"""
VALID_PUBLISHERS = """\
publishers:
  - {domain: exemple.example, name: Éditeur Exemple, kind: media, trust_tier: identified_media}
"""


def _registry(tmp_path: Path, persons: str = VALID_PERSONS, publishers: str = VALID_PUBLISHERS):
    (tmp_path / "persons.yaml").write_text(persons, encoding="utf-8")
    (tmp_path / "publishers.yaml").write_text(publishers, encoding="utf-8")
    return tmp_path


@pytest.fixture
def _settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", "postgresql+psycopg://user:unused@127.0.0.1:1/db")
    monkeypatch.setenv("PAROLES_REGISTRY_MIN_PERSONS_PER_FAMILY", "1")


@pytest.mark.usefixtures("_settings_env")
def test_registry_validate_accepts_valid_files(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["registry", "validate", "--dir", str(_registry(tmp_path))])

    assert result.exit_code == 0
    assert "persons.yaml: 5 persons, 5 in MVP scope" in result.output
    assert "publishers.yaml: 1 publishers" in result.output
    assert "The registry is valid." in result.output


@pytest.mark.usefixtures("_settings_env")
def test_registry_validate_reports_every_problem_and_fails(tmp_path: Path) -> None:
    folder = _registry(
        tmp_path,
        persons=VALID_PERSONS.replace("family: center", "family: centre"),
        publishers=VALID_PUBLISHERS.replace("kind: media", "kind: journal"),
    )

    result = CliRunner().invoke(app, ["registry", "validate", "--dir", str(folder)])

    assert result.exit_code == 1
    assert "persons.yaml: entry 3 (Q3): family: " in result.output
    assert "publishers.yaml: entry 1 (exemple.example): kind: " in result.output
    assert "2 problem(s) found." in result.output
    assert "The registry is valid." not in result.output


@pytest.mark.usefixtures("_settings_env")
def test_registry_validate_fails_on_an_unbalanced_grid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAROLES_REGISTRY_MIN_PERSONS_PER_FAMILY", "2")
    persons = VALID_PERSONS + (
        "  - {qid: Q6, display_name: Personne F, family: center, in_mvp_scope: true}\n"
    )

    result = CliRunner().invoke(
        app, ["registry", "validate", "--dir", str(_registry(tmp_path, persons=persons))]
    )

    assert result.exit_code == 1
    assert "family right: 1 in MVP scope, the minimum is 2" in result.output
    assert "family center" not in result.output
    assert "4 problem(s) found." in result.output


@pytest.mark.usefixtures("_settings_env")
def test_registry_validate_reports_a_missing_folder(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["registry", "validate", "--dir", str(tmp_path / "absent")])

    assert result.exit_code == 1
    assert "persons.yaml: file not found" in result.output
    assert "publishers.yaml: file not found" in result.output
