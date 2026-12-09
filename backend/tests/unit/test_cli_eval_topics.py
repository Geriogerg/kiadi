# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval topics` and `topics-import` (roadmap S14): no database, no model.

The synthetic passages of ``tests/fixtures/search``, the synthetic taxonomy of
``tests/fixtures/topics`` and the hashing embedder.
"""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from typer.testing import CliRunner

from paroles.adapters.eval_files import check_lock, read_jsonl, write_jsonl
from paroles.cli import eval_topics
from paroles.cli.main import app
from paroles.domain.eval_topics import SampledPassage, TopicItem

FIXTURES = Path(__file__).parents[1] / "fixtures"
TOPICS = FIXTURES / "topics"
_LINES = (FIXTURES / "search" / "corpus.jsonl").read_text("utf-8").splitlines()
CORPUS = {row["key"]: row["text"] for row in map(json.loads, _LINES)}
GOLD = {
    "t-a-retraite": ("retraites",),
    "t-a-hopital": ("sante",),
    "t-b-banque": ("banques",),
    "t-b-langues": ("langues-regionales",),
    "t-a-nucleaire": ("energie",),
    "t-a-lait": (),
    "t-b-peche": (),
    "t-a-police": (),
}
CONFIG = "embedder: qwen3-embedding-0.6b\nthreshold: 0.3\n"


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch, hashing_embedder: Any) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", "postgresql+psycopg://user:unused@127.0.0.1:1/db")
    embedder = hashing_embedder()
    monkeypatch.setattr(eval_topics, "load_embedder", lambda *_, **__: embedder)


def _items(gold: dict[str, tuple[str, ...]] = GOLD) -> list[TopicItem]:
    return [
        TopicItem(passage_id=UUID(int=number), text=CORPUS[key], topics=topics)
        for number, (key, topics) in enumerate(gold.items(), start=1)
    ]


def _dataset(tmp_path: Path, items: list[TopicItem]) -> Path:
    folder = tmp_path / "topics_v1"
    folder.mkdir()
    write_jsonl(folder / "dev.jsonl", items)
    return folder


def _measure(tmp_path: Path, dataset: Path, *extra: str) -> Any:
    config = tmp_path / "centroid.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    thresholds = tmp_path / "thresholds.yaml"
    if not thresholds.exists():
        thresholds.write_text("topics:\n  micro_f1: {min: 0.75}\n", encoding="utf-8")
    args = ["eval", "topics", "--config", str(config), "--dataset", str(dataset)]
    args += ["--dir", str(TOPICS), "--results", str(tmp_path / "results")]
    args += ["--thresholds", str(thresholds), *extra]
    return CliRunner().invoke(app, args)


def test_eval_topics_writes_a_result_and_the_leaderboard(tmp_path: Path) -> None:
    result = _measure(tmp_path, _dataset(tmp_path, _items()))

    assert result.exit_code == 0, result.output
    assert "8 passages of dev, 3 without a gold theme" in result.output
    assert "micro-F1 1.000" in result.output
    (written,) = (tmp_path / "results").glob("*_topics_v1-dev_centroid.json")
    stored = json.loads(written.read_text("utf-8"))
    assert stored["task"] == "topics"
    assert stored["report"]["metrics"]["micro_f1"]["value"] == 1.0
    assert stored["systems"]["embedding_model"] == "test/hashing@1"
    assert set(stored["systems"]) == {"method_version", "taxonomy_version", "embedding_model"}
    leaderboard = (tmp_path / "results" / "LEADERBOARD.md").read_text("utf-8")
    assert "## topics_v1 · dev" in leaderboard
    assert "### Thèmes" in leaderboard
    assert f"[JSON]({written.name})" in leaderboard


def test_eval_topics_says_whether_the_bound_is_met(tmp_path: Path) -> None:
    met = _measure(tmp_path, _dataset(tmp_path, _items()))
    # The same passages with wrong gold labels: the system now disagrees with most of them.
    wrong = dict.fromkeys(GOLD, ("ecole",))
    (tmp_path / "other").mkdir()
    missed = _measure(tmp_path / "other", _dataset(tmp_path / "other", _items(wrong)))

    assert "bound met: micro_f1 at least 0.75" in met.output
    assert missed.exit_code == 0  # a measure, not a gate
    assert "bound NOT met: micro_f1 = 0.000, under its minimum 0.75" in missed.output


def test_eval_topics_refuses_a_gold_label_outside_the_taxonomy(tmp_path: Path) -> None:
    items = _items({"t-a-retraite": ("retraites", "fiscalite")})

    result = _measure(tmp_path, _dataset(tmp_path, items))

    assert result.exit_code == 1
    assert "themes the taxonomy lacks: fiscalite" in result.output
    assert not (tmp_path / "results").exists()
    # The test half is measured only while its lock is intact.
    write_jsonl(tmp_path / "topics_v1" / "test.jsonl", _items())  # written by hand: no lock
    unlocked = _measure(tmp_path, tmp_path / "topics_v1", "--split", "test")
    assert unlocked.exit_code == 1
    assert "LOCK.json" in unlocked.output


def _export(sample: list[SampledPassage], themes: dict[int, list[str]]) -> list[dict[str, Any]]:
    return [
        {
            "id": index,
            "data": {"item_id": str(passage.passage_id), "passage": passage.text},
            "annotations": [
                {
                    "completed_by": 1,
                    "result": [
                        {
                            "from_name": "topics",
                            "type": "choices",
                            "value": {"choices": themes.get(index, ["none"])},
                        }
                    ],
                }
            ],
        }
        for index, passage in enumerate(sample)
    ]


def test_topics_import_writes_the_halves_and_locks_the_test_one(tmp_path: Path) -> None:
    dataset = tmp_path / "topics_v1"
    dataset.mkdir()
    sample = [
        SampledPassage(passage_id=UUID(int=number), text=text)
        for number, text in enumerate(list(CORPUS.values())[:9], start=1)
    ]
    write_jsonl(dataset / "sample.jsonl", sample)
    export = tmp_path / "export.json"
    args = ["eval", "topics-import", "--dataset", str(dataset), "--export", str(export)]
    args += ["--dir", str(TOPICS)]

    export.write_text(json.dumps(_export(sample[:8], {})), encoding="utf-8")
    incomplete = CliRunner().invoke(app, args)
    assert incomplete.exit_code == 1
    assert "1 passages of the sample are not in the export" in incomplete.output
    assert not (dataset / "test.jsonl").exists()

    export.write_text(json.dumps(_export(sample, {0: ["retraites", "sante"]})), encoding="utf-8")
    done = CliRunner().invoke(app, args)
    again = CliRunner().invoke(app, args)

    assert done.exit_code == 0, done.output
    assert "5 passages in dev, 4 in test (locked)" in done.output
    dev = read_jsonl(dataset / "dev.jsonl", TopicItem)
    test = read_jsonl(dataset / "test.jsonl", TopicItem)
    assert (len(dev), len(test)) == (5, 4)
    assert {item.passage_id for item in (*dev, *test)} == {item.passage_id for item in sample}
    (labelled,) = [item for item in (*dev, *test) if item.topics]
    assert (labelled.passage_id, labelled.topics) == (UUID(int=1), ("retraites", "sante"))
    assert check_lock(dataset) == []
    lock = json.loads((dataset / "LOCK.json").read_text("utf-8"))
    assert (lock["locked"], lock["items"]) == ("test.jsonl", 4)
    assert again.exit_code == 1
    assert "locked" in again.output
