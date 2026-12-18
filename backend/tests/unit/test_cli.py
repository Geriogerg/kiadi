# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from importlib.metadata import version
from pathlib import Path
from typing import Any, ClassVar

import pytest
from typer.testing import CliRunner

from paroles.application.registry import AccountChanges, PersonSync, SyncAction
from paroles.cli.main import app
from paroles.cli.registry import sync_line
from paroles.domain.entry_format import json_schema_text


def test_version_command_prints_package_version() -> None:
    result = CliRunner().invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == version("paroles")


VALID_PERSONS = """\
persons:
  - {qid: Q1, display_name: Personne A, in_mvp_scope: true}
  - {qid: Q2, display_name: Personne B, in_mvp_scope: true}
  - {qid: Q3, display_name: Personne C, in_mvp_scope: true}
  - {qid: Q4, display_name: Personne D, in_mvp_scope: true}
  - {qid: Q5, display_name: Personne E, in_mvp_scope: true}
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
        persons=VALID_PERSONS.replace("qid: Q3,", "qid: Q03,"),
        publishers=VALID_PUBLISHERS.replace("kind: media", "kind: journal"),
    )

    result = CliRunner().invoke(app, ["registry", "validate", "--dir", str(folder)])

    assert result.exit_code == 1
    assert "persons.yaml: entry 3 (Q03): qid: " in result.output
    assert "publishers.yaml: entry 1 (exemple.example): kind: " in result.output
    assert "2 problem(s) found." in result.output
    assert "The registry is valid." not in result.output


VALID_TOPICS = """\
topics:
  - {slug: sante, label_fr: Santé, definition_fr: "L'hôpital et les soins."}
  - {slug: retraites, label_fr: Retraites, definition_fr: "Les pensions."}
"""


@pytest.mark.usefixtures("_settings_env")
def test_validate_checks_the_topics_file(tmp_path: Path) -> None:
    folder = _registry(tmp_path)

    absent = CliRunner().invoke(app, ["registry", "validate", "--dir", str(folder)])
    (folder / "topics.yaml").write_text(VALID_TOPICS, encoding="utf-8")
    valid = CliRunner().invoke(app, ["registry", "validate", "--dir", str(folder)])
    (folder / "topics.yaml").write_text(
        VALID_TOPICS.replace("slug: retraites", "slug: sante"), encoding="utf-8"
    )
    invalid = CliRunner().invoke(app, ["registry", "validate", "--dir", str(folder)])

    # Themes are optional: a registry without the file is valid, and says it has none.
    assert absent.exit_code == 0
    assert "topics.yaml: absent, no topic is defined" in absent.output
    assert valid.exit_code == 0
    assert "topics.yaml: 2 topics" in valid.output
    assert invalid.exit_code == 1
    assert "topics.yaml: entry 2 (sante): slug: duplicate of entry 1" in invalid.output


@pytest.mark.usefixtures("_settings_env")
def test_a_sync_line_says_the_x_accounts_added_and_removed() -> None:
    # ADR-0034 point 15: what the sync changes of the checked accounts and of Wikidata's.
    # Invented handles.
    created = PersonSync(
        "Q1000001",
        "Personne Exemple",
        SyncAction.CREATED,
        affiliations=2,
        x_accounts=AccountChanges(added=("compte_fictif",)),
        x_accounts_wikidata=AccountChanges(added=("ancien_compte",)),
    )
    updated = PersonSync(
        "Q1000001",
        "Personne Exemple",
        SyncAction.UPDATED,
        changed_fields=("x_accounts", "x_accounts_wikidata"),
        x_accounts=AccountChanges(added=("compte_bis",), removed=("compte_fictif",)),
        x_accounts_wikidata=AccountChanges(removed=("ancien_compte",)),
    )

    assert sync_line(created) == (
        "created    Q1000001   Personne Exemple (2 affiliations)"
        " (X: +@compte_fictif; X by Wikidata: +@ancien_compte)"
    )
    assert sync_line(updated) == (
        "updated    Q1000001   Personne Exemple: x_accounts, x_accounts_wikidata"
        " (X: +@compte_bis -@compte_fictif; X by Wikidata: -@ancien_compte)"
    )
    # Without a Wikidata item, what persons.yaml alone decides is written all the same.
    not_found = PersonSync(
        "Q1000001",
        "Personne Exemple",
        SyncAction.NOT_FOUND,
        changed_fields=("x_accounts",),
        x_accounts=AccountChanges(removed=("compte_fictif",)),
    )
    assert sync_line(not_found) == (
        "not_found  Q1000001   Personne Exemple: x_accounts (X: -@compte_fictif)"
    )


def test_registry_validate_reports_a_missing_folder(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["registry", "validate", "--dir", str(tmp_path / "absent")])

    assert result.exit_code == 1
    assert "persons.yaml: file not found" in result.output
    assert "publishers.yaml: file not found" in result.output


def test_data_schema_prints_the_published_json_schema() -> None:
    result = CliRunner().invoke(app, ["data", "schema"])

    assert result.exit_code == 0
    assert result.stdout == json_schema_text()


ENTRY = {
    "format": "paroles.statement/1",
    "person": {"wikidata_qid": "Q123456789"},
    "text": "Texte d'exemple, inventé pour le test.",
    "language": "fr",
    "source": {"url": "https://exemple.example/a", "kind": "speech_text", "license": "etalab-2.0"},
    "attribution": {"method": "manual"},
    "provenance": {
        "adapter": "manual",
        "adapter_version": "1",
        "retrieved_at": "2026-12-02T10:00:00+00:00",
    },
}


@pytest.mark.usefixtures("_settings_env")
def test_import_lists_every_error_of_an_invalid_file_and_writes_nothing(tmp_path: Path) -> None:
    # The database address is unreachable: the file is refused before any connection.
    path = tmp_path / "entries.jsonl"
    lines = [json.dumps(ENTRY), json.dumps(ENTRY | {"layer": "curated"}), "{broken"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = CliRunner().invoke(app, ["import", str(path), "--as", "bot:an"])

    assert result.exit_code == 1
    assert "line 2, field layer" in result.output
    assert "line 3: not valid JSON" in result.output
    assert "2 errors: nothing was imported." in result.output


# S17: the owner's URL is given to the migrations container alone; elsewhere these commands
# say what is missing, without a traceback.
@pytest.mark.parametrize("command", [["admin", "seed"], ["admin", "enable-app-role"]])
def test_seed_and_enable_app_role_without_the_owner_url_stop_in_one_line(
    monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    monkeypatch.delenv("PAROLES_DATABASE_URL", raising=False)
    monkeypatch.setenv(
        "PAROLES_APP_DATABASE_URL", "postgresql+psycopg://paroles_app:unused@127.0.0.1:1/db"
    )

    result = CliRunner().invoke(app, command)

    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "PAROLES_DATABASE_URL is not set" in result.stderr
    assert "Traceback" not in result.output
    assert "unused" not in result.output


class _WarmEmbedder:
    model_id = "fake-embedder@rev"

    def __init__(self) -> None:
        self.queries: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return [1.0, 0.0]


class _WarmReranker:
    model_id = "fake-reranker@rev"

    def __init__(self) -> None:
        self.pairs: list[tuple[str, list[str]]] = []

    def score(self, query: str, texts: list[str]) -> list[float]:
        self.pairs.append((query, list(texts)))
        return [0.5 for _ in texts]


class _WarmNli:
    """Stands for the NLI classifier: records how it is built and what it classifies."""

    built: ClassVar[list[dict[str, Any]]] = []
    classified: ClassVar[list[str]] = []

    def __init__(self, **options: Any) -> None:
        _WarmNli.built.append(options)
        self.engine_version = "fake-nli@rev"

    async def classify(self, hypothesis: str, passage: Any) -> Any:
        _WarmNli.classified.append(passage.text)


# S32-T8: the image holds the weights of the NLI model when it classifies the passages, so that
# the server runs it offline; not when another engine does.
@pytest.mark.usefixtures("_settings_env")
@pytest.mark.parametrize(("engine", "loaded"), [("nli", True), ("none", False)])
def test_warm_up_loads_the_nli_model_when_it_is_the_stance_engine(
    monkeypatch: pytest.MonkeyPatch, engine: str, *, loaded: bool
) -> None:
    monkeypatch.setenv("PAROLES_STANCE_ENGINE", engine)
    monkeypatch.setattr("paroles.cli.index.load_embedder", lambda *_, **__: _WarmEmbedder())
    monkeypatch.setattr("paroles.cli.index.load_reranker", lambda *_, **__: None)
    monkeypatch.setattr("paroles.cli.index.NliStanceClassifier", _WarmNli)
    _WarmNli.built, _WarmNli.classified = [], []

    result = CliRunner().invoke(app, ["index", "warm-up"])

    assert result.exit_code == 0, result.output
    assert len(_WarmNli.classified) == (1 if loaded else 0)
    assert ("fake-nli@rev" in result.stdout) is loaded
    if loaded:
        revision = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
        assert _WarmNli.built == [{"revision": revision, "device": "cpu"}]


# S17: the image loads every model the settings name when it is built, so that the server
# runs offline (HF_HUB_OFFLINE=1) and a missing weight shows at build, not at the first search.
@pytest.mark.usefixtures("_settings_env")
@pytest.mark.parametrize("with_reranker", [False, True])
def test_warm_up_loads_every_model_the_settings_name(
    monkeypatch: pytest.MonkeyPatch, *, with_reranker: bool
) -> None:
    embedder, reranker = _WarmEmbedder(), _WarmReranker()
    monkeypatch.setattr("paroles.cli.index.load_embedder", lambda *_, **__: embedder)
    monkeypatch.setattr(
        "paroles.cli.index.load_reranker", lambda *_, **__: reranker if with_reranker else None
    )
    monkeypatch.setattr("paroles.cli.index.NliStanceClassifier", _WarmNli)

    result = CliRunner().invoke(app, ["index", "warm-up"])

    assert result.exit_code == 0, result.output
    assert len(embedder.queries) == 1
    assert "fake-embedder@rev" in result.stdout
    assert len(reranker.pairs) == (1 if with_reranker else 0)
    assert ("fake-reranker@rev" in result.stdout) is with_reranker
