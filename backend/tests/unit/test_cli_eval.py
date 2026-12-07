# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval …` on the files of an evaluation set (roadmap S08)."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from paroles.cli.main import app
from paroles.domain.eval_set import Hypothesis, JudgedItem, dump_jsonl

AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC).isoformat()
STANCES = ["supports", "contradicts", "nuanced"]


def item(n: int, hypothesis_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "item_id": f"i-{n:012x}",
        "hypothesis_id": hypothesis_id,
        "person_qid": "Q42",
        "passage_id": f"01938c3e-0000-7000-8000-{n:012x}",
        "statement_id": f"01938c3e-0000-7000-8000-{n:012x}",
        "segmenter_version": "1",
        "text": "Un passage.",
        "source_url": "https://example.org/seance",
        "source_kind": "parliament_record",
    } | overrides


def write_dataset(folder: Path, *, with_gold: bool = True) -> list[JudgedItem]:
    hypotheses = [
        Hypothesis(
            id=f"v1-{h:03d}",
            person_qid="Q42",
            text=f"hypothèse {h}",
            sensitive=h % 3 == 0,
            expected_in_corpus=True,
            phrasing="affirmative",  # type: ignore[arg-type]  # parsed
        )
        for h in range(10)
    ]
    items = [
        JudgedItem.model_validate(
            item(
                h * 4 + i,
                f"v1-{h:03d}",
                annotations=[
                    {
                        "annotator": "ann1",
                        "relevance": 2,
                        "stance": STANCES[(h + i) % 3],
                        "annotated_at": AT,
                    }
                ]
                if with_gold
                else [],
                gold={"relevance": 2, "stance": STANCES[(h + i) % 3]} if with_gold else None,
            )
        )
        for h in range(10)
        for i in range(4)
    ]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "hypotheses.jsonl").write_text("".join(dump_jsonl(hypotheses)), encoding="utf-8")
    (folder / "items.jsonl").write_text("".join(dump_jsonl(items)), encoding="utf-8")
    return items


# 17
def test_split_writes_lock_and_refuses_to_overwrite_test(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    items = write_dataset(dataset)
    command = ["eval", "split", "--dataset", str(dataset), "--seed", "42", "--test-ratio", "0.6"]

    result = CliRunner().invoke(app, command)

    assert result.exit_code == 0, result.output
    test_bytes = (dataset / "test.jsonl").read_bytes()
    lock = json.loads((dataset / "LOCK.json").read_text(encoding="utf-8"))
    assert lock["sha256"] == hashlib.sha256(test_bytes).hexdigest()
    assert lock["seed"] == 42
    assert lock["test_ratio"] == 0.6
    assert set(lock["dev_hypotheses"]) | set(lock["test_hypotheses"]) == {
        f"v1-{h:03d}" for h in range(10)
    }
    dev = (dataset / "dev.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(dev) + len(test_bytes.splitlines()) == len(items)
    assert lock["items"] == len(test_bytes.splitlines())

    again = CliRunner().invoke(app, command)

    assert again.exit_code == 1
    assert "locked" in again.output
    assert (dataset / "test.jsonl").read_bytes() == test_bytes


def test_split_refuses_items_without_gold(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset, with_gold=False)

    result = CliRunner().invoke(app, ["eval", "split", "--dataset", str(dataset)])

    assert result.exit_code == 1
    assert "no gold label" in result.output
    assert not (dataset / "test.jsonl").exists()
    assert not (dataset / "LOCK.json").exists()


def annotated(n: int, hypothesis_id: str, *labels: tuple[str, int, str | None]) -> JudgedItem:
    return JudgedItem.model_validate(
        item(
            n,
            hypothesis_id,
            annotations=[
                {"annotator": who, "relevance": grade, "stance": stance, "annotated_at": AT}
                for who, grade, stance in labels
            ],
        )
    )


# 20
def test_agreement_prints_alpha_kappa_and_confusion(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset)  # v1-000 to v1-009; v1-000, v1-003, v1-006, v1-009 sensitive
    items = [
        annotated(1, "v1-000", ("ann1", 2, "supports"), ("ann2", 2, "supports")),
        annotated(2, "v1-000", ("ann1", 2, "contradicts"), ("ann2", 1, "contradicts")),
        annotated(3, "v1-001", ("ann1", 1, "nuanced"), ("ann2", 2, "supports")),
        annotated(4, "v1-001", ("ann1", 0, None), ("ann2", 0, None)),
        annotated(5, "v1-001", ("ann1", 2, "supports")),
        annotated(6, "v1-002", ("ann1", 2, "supports")),
        annotated(7, "v1-003", ("ann1", 0, None)),
        annotated(8, "v1-003", ("ann2", 0, None)),
        annotated(9, "v1-003", ("ann1", 1, "nuanced"), ("ann2", 1, "nuanced")),
        annotated(10, "v1-003", ("ann1", 2, "supports"), ("ann2", 0, None)),
        JudgedItem.model_validate(item(11, "v1-003")),  # not annotated yet
    ]
    (dataset / "items.jsonl").write_text("".join(dump_jsonl(items)), encoding="utf-8")

    result = CliRunner().invoke(app, ["eval", "agreement", "--dataset", str(dataset)])

    assert result.exit_code == 0, result.output
    out = result.output
    assert "annotated items: 10 of 11" in out
    assert "double-annotated: 6 (60%)" in out
    assert "sensitive hypotheses: 4 of 6 items double-annotated" in out
    # Stance, the 4 passages both found relevant (items 1, 2, 3, 9): supports 3, contradicts 2,
    # nuanced 3 (n = 8); 2 disagreeing pairs; 1 - 7 * 2 / (64 - 22) = 0.667.
    assert "stance alpha (nominal, 4 passages both found relevant): 0.667" in out
    assert "below the 0.67 threshold" in out
    # Labels, off_subject for relevance 0, six units: supports 4, contradicts 2, nuanced 3,
    # off_subject 3 (n = 12); 4 disagreeing pairs; 1 - 11 * 4 / (144 - 38) = 0.585.
    assert "label alpha (nominal, off_subject for relevance 0): 0.585" in out
    assert "relevance kappa (linear): " in out
    assert "supports" in out
    assert "off_subject" in out


def test_export_ls_writes_the_tasks_of_each_pass(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset)
    items = [
        annotated(1, "v1-000", ("ann1", 2, "supports")),  # sensitive, labelled once
        annotated(2, "v1-001", ("ann1", 2, "supports"), ("ann2", 2, "contradicts")),
        JudgedItem.model_validate(item(3, "v1-001")),
        annotated(4, "v1-001", ("ann1", 0, None)),
    ]
    (dataset / "items.jsonl").write_text("".join(dump_jsonl(items)), encoding="utf-8")

    def export(*args: str) -> list[dict[str, Any]]:
        out = tmp_path / "tasks.json"
        command = ["eval", "export-ls", "--dataset", str(dataset), "--out", str(out), *args]
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 0, result.output
        tasks: list[dict[str, Any]] = json.loads(out.read_text(encoding="utf-8"))
        return tasks

    def ids(tasks: list[dict[str, Any]]) -> list[str]:
        return [task["data"]["item_id"] for task in tasks]

    assert ids(export("--pass", "first")) == [items[2].item_id]
    # 3 annotated, 1 double: a share of 0.3 needs none more, but the sensitive item goes.
    assert ids(export("--pass", "second", "--share", "0.3")) == [items[0].item_id]
    adjudication = export("--pass", "adjudication")
    assert ids(adjudication) == [items[1].item_id]
    assert adjudication[0]["data"]["earlier"].startswith("Étiquettes précédentes")


def ls_task(item_id: str, user: int, relevance: str, stance: str | None) -> dict[str, Any]:
    results = [
        {"type": "choices", "value": {"choices": [relevance]}, "from_name": "relevance"},
        *(
            [{"type": "choices", "value": {"choices": [stance]}, "from_name": "stance"}]
            if stance
            else []
        ),
    ]
    return {
        "id": 1,
        "data": {"item_id": item_id},
        "annotations": [
            {
                "completed_by": user,
                "result": results,
                "was_cancelled": False,
                "updated_at": "2026-12-07T11:00:00Z",
            }
        ],
    }


def test_import_ls_merges_labels_into_the_items(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    items = write_dataset(dataset, with_gold=False)
    export = tmp_path / "export.json"
    export.write_text(
        json.dumps(
            [ls_task(items[0].item_id, 7, "2", "supports"), ls_task(items[1].item_id, 7, "0", None)]
        ),
        encoding="utf-8",
    )
    command = ["eval", "import-ls", str(export), "--dataset", str(dataset), "--annotator", "7=ann2"]

    result = CliRunner().invoke(app, command)

    assert result.exit_code == 0, result.output
    assert "2 labels imported" in result.output
    lines = (dataset / "items.jsonl").read_text(encoding="utf-8").splitlines()
    merged = [JudgedItem.model_validate_json(line) for line in lines]
    assert [a.annotator for a in merged[0].annotations] == ["ann2"]
    assert merged[0].annotations[0].stance == "supports"
    assert merged[2].annotations == ()

    unmapped = CliRunner().invoke(app, command[:-2])
    assert unmapped.exit_code == 1
    assert "user 7 has no pseudonym" in unmapped.output


def test_gold_settles_labels_writes_qrels_and_lists_conflicts(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset)
    items = [
        annotated(1, "v1-000", ("ann1", 2, "supports"), ("ann2", 2, "supports")),
        annotated(2, "v1-000", ("ann1", 2, "supports"), ("ann2", 1, "contradicts")),
        annotated(3, "v1-001", ("ann1", 0, None)),
        JudgedItem.model_validate(item(4, "v1-001")),
    ]
    (dataset / "items.jsonl").write_text("".join(dump_jsonl(items)), encoding="utf-8")

    result = CliRunner().invoke(app, ["eval", "gold", "--dataset", str(dataset)])

    assert result.exit_code == 0, result.output
    assert "2 gold labels, 1 conflict, 1 item not labelled" in result.output
    assert items[1].item_id in result.output  # the conflict, to adjudicate
    lines = (dataset / "items.jsonl").read_text(encoding="utf-8").splitlines()
    settled = [JudgedItem.model_validate_json(line) for line in lines]
    assert [item.gold is not None for item in settled] == [True, False, True, False]
    qrels = [
        json.loads(line)
        for line in (dataset / "qrels.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert qrels == [
        {"hypothesis_id": "v1-000", "passage_id": str(items[0].passage_id), "relevance": 2},
        {"hypothesis_id": "v1-001", "passage_id": str(items[2].passage_id), "relevance": 0},
    ]


def test_commands_refuse_duplicate_hypothesis_ids(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset)
    with (dataset / "hypotheses.jsonl").open("a", encoding="utf-8") as lines:
        lines.write(
            '{"id":"v1-003","person_qid":"Q7","text":"une autre hypothèse","sensitive":false,'
            '"expected_in_corpus":true,"phrasing":"affirmative"}\n'
        )

    for command in (
        ["eval", "export-ls", "--dataset", str(dataset), "--out", str(tmp_path / "t.json")],
        ["eval", "agreement", "--dataset", str(dataset)],
        ["eval", "split", "--dataset", str(dataset)],
    ):
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 1, command
        assert "v1-003" in result.output


def test_import_ls_refuses_an_ambiguous_annotator_mapping(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    items = write_dataset(dataset, with_gold=False)
    export = tmp_path / "export.json"
    export.write_text(json.dumps([ls_task(items[0].item_id, 1, "0", None)]), encoding="utf-8")
    command = ["eval", "import-ls", str(export), "--dataset", str(dataset)]

    same_pseudonym = CliRunner().invoke(
        app, [*command, "--annotator", "1=ann1", "--annotator", "2=ann1"]
    )
    same_user = CliRunner().invoke(
        app, [*command, "--annotator", "1=ann1", "--annotator", "1=ann2"]
    )

    assert same_pseudonym.exit_code == 2
    assert "ann1" in same_pseudonym.output
    assert same_user.exit_code == 2
    assert "user 1" in same_user.output


def test_export_ls_creates_the_folder_of_its_output(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset, with_gold=False)
    out = tmp_path / "data" / "annotation" / "v1-pass1.json"

    result = CliRunner().invoke(
        app, ["eval", "export-ls", "--dataset", str(dataset), "--out", str(out)]
    )

    assert result.exit_code == 0, result.output
    assert len(json.loads(out.read_text(encoding="utf-8"))) == 40


def test_commands_refuse_a_missing_dataset_folder(tmp_path: Path) -> None:
    missing = str(tmp_path / "nowhere")
    export = tmp_path / "export.json"
    export.write_text("[]", encoding="utf-8")

    for command in (
        ["eval", "split", "--dataset", missing],
        ["eval", "gold", "--dataset", missing],
        ["eval", "agreement", "--dataset", missing],
        ["eval", "export-ls", "--dataset", missing, "--out", str(tmp_path / "t.json")],
        ["eval", "import-ls", str(export), "--dataset", missing],
        ["eval", "build-pool", "--dataset", missing],
    ):
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 2, command
        assert "does not exist" in result.output, command


def write_config(folder: Path, name: str = "lexical", body: str = "retriever: lexical\n") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.yaml"
    path.write_text(body, encoding="utf-8")
    return path


# S09 T36
def test_eval_retrieval_refuses_test_split_with_a_broken_lock(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dataset(dataset)
    config = write_config(tmp_path / "configs")
    command = ["eval", "retrieval", "--config", str(config), "--dataset", str(dataset)]
    results = ["--results", str(tmp_path / "results")]

    no_split = CliRunner().invoke(app, [*command, *results])
    assert no_split.exit_code == 1
    assert "dev.jsonl" in no_split.output
    assert "paroles eval split" in no_split.output

    (dataset / "test.jsonl").write_text("", encoding="utf-8")  # no LOCK.json
    unlocked = CliRunner().invoke(app, [*command, "--split", "test", *results])
    assert unlocked.exit_code == 1
    assert "LOCK.json" in unlocked.output

    bad = write_config(tmp_path / "configs", "bad", "retriever: lexical\nembeder: bge-m3\n")
    malformed = CliRunner().invoke(
        app, ["eval", "retrieval", "--config", str(bad), "--dataset", str(dataset), *results]
    )
    assert malformed.exit_code == 1
    assert "embeder" in malformed.output
    assert not (tmp_path / "results").exists()


# S09 T37
def test_eval_leaderboard_regenerates_the_file(tmp_path: Path) -> None:
    results = tmp_path / "results"

    empty = CliRunner().invoke(app, ["eval", "leaderboard", "--results", str(results)])

    assert empty.exit_code == 0, empty.output
    assert "Aucun résultat" in (results / "LEADERBOARD.md").read_text(encoding="utf-8")
    (results / "2027-01-10_abc1234_x.json").write_text("{", encoding="utf-8")
    broken = CliRunner().invoke(app, ["eval", "leaderboard", "--results", str(results)])
    assert broken.exit_code == 1
    assert "2027-01-10_abc1234_x.json" in broken.output
