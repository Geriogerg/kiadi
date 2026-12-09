# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval stance` (roadmap S10): a split of the set, or the synthetic smoke cases.

No network: the majority baseline, a refusing fake, or a cassette. Synthetic text only.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paroles.adapters.eval_files import read_jsonl
from paroles.adapters.ml.mistral_stance import PROMPT
from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.cli.main import app
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.eval_set import Hypothesis, JudgedItem, dump_jsonl
from paroles.domain.stance import LlmUsage, Span, StanceInput, StanceOutcome, StanceResult

SMOKE = Path(__file__).parents[1] / "fixtures/stance/smoke.jsonl"
AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC).isoformat()
STANCES = ["supports", "contradicts", "nuanced", None]
MAJORITY = "classifier: majority\nmajority_label: nuanced\n"
SMALL = (
    "classifier: mistral\nmodel: mistral-small-2603\n"
    "prices: {input_eur_per_mtok: 0.17, output_eur_per_mtok: 0.66}\n"
)


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", "postgresql+psycopg://user:unused@127.0.0.1:1/db")


def write_dev_split(folder: Path) -> None:
    hypotheses = [
        Hypothesis(
            id=f"v1-{h:03d}",
            person_qid="Q42",
            text=f"L'orateur veut la mesure {h}.",
            sensitive=False,
            expected_in_corpus=True,
            phrasing="affirmative",  # type: ignore[arg-type]  # parsed
        )
        for h in range(4)
    ]
    items = [
        JudgedItem.model_validate(
            {
                "item_id": f"i-{h * 4 + i:012x}",
                "hypothesis_id": f"v1-{h:03d}",
                "person_qid": "Q42",
                "passage_id": f"01938c3e-0000-7000-8000-{h * 4 + i:012x}",
                "statement_id": f"01938c3e-0000-7000-8000-{h * 4 + i:012x}",
                "segmenter_version": "1",
                "text": f"Un passage synthétique {h * 4 + i}.",
                "source_url": "https://example.org/seance",
                "source_kind": "parliament_record",
                "gold": {"relevance": 0}
                if STANCES[i] is None
                else {"relevance": 2, "stance": STANCES[i]},
            }
        )
        for h in range(4)
        for i in range(4)
    ]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "hypotheses.jsonl").write_text("".join(dump_jsonl(hypotheses)), encoding="utf-8")
    (folder / "dev.jsonl").write_text("".join(dump_jsonl(items)), encoding="utf-8")


def write_config(folder: Path, name: str, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def invoke(*arguments: str) -> Any:
    return CliRunner().invoke(app, ["eval", "stance", *arguments])


# S10-T61
def test_a_split_run_writes_a_result_and_the_leaderboard(tmp_path: Path) -> None:
    dataset = tmp_path / "datasets" / "v1"
    write_dev_split(dataset)
    config = write_config(tmp_path / "configs", "majority", MAJORITY)

    done = invoke("--config", str(config), "--dataset", str(dataset))

    assert done.exit_code == 0, done.output
    [result_file] = (tmp_path / "results").glob("*.json")
    result = json.loads(result_file.read_text(encoding="utf-8"))
    assert result_file.name.endswith("_v1-dev_majority.json")
    assert (result["task"], result["split"], result["report"]["cases"]) == ("stance", "dev", 16)
    assert result["systems"]["engine"] == "majority"
    assert "### Position" in (tmp_path / "results" / "LEADERBOARD.md").read_text(encoding="utf-8")
    assert "macro_f1" in done.output
    assert "cost of the run: 0.0000 €" in done.output


# S10-T70 (evaluation review): a --cases run writes nothing, so the terminal shows it all.
def test_a_run_prints_the_figures_of_each_class_and_the_confusion_matrix(tmp_path: Path) -> None:
    dataset = tmp_path / "datasets" / "v1"
    write_dev_split(dataset)
    config = write_config(tmp_path / "configs", "majority", MAJORITY)

    done = invoke("--config", str(config), "--dataset", str(dataset))

    rows = [line.split() for line in done.output.splitlines()]
    # Always nuanced, 4 cases of each gold label: nuanced is right 4 times out of 16.
    assert ["nuanced", "4", "0.250", "1.000", "0.400"] in rows
    assert ["supports", "4", "-", "0.000", "0.000"] in rows
    assert ["supports", "contradicts", "nuanced", "off_topic", "error"] in rows
    assert ["off_topic", "0", "0", "4", "0", "0"] in rows


# S10-T62
def test_the_test_split_needs_its_lock(tmp_path: Path) -> None:
    dataset = tmp_path / "v1"
    write_dev_split(dataset)
    (dataset / "test.jsonl").write_text("", encoding="utf-8")  # no LOCK.json
    config = write_config(tmp_path / "configs", "majority", MAJORITY)

    done = invoke("--config", str(config), "--dataset", str(dataset), "--split", "test")

    assert done.exit_code == 1
    assert "LOCK.json" in done.output


# S10-T63
def test_cassettes_replay_the_smoke_cases_only(tmp_path: Path) -> None:
    # As T61: a run would write to datasets/../results, the folder checked below.
    dataset = tmp_path / "datasets" / "v1"
    write_dev_split(dataset)
    config = write_config(tmp_path / "configs", "small", SMALL)
    cassette = str(tmp_path / "small.jsonl")

    with_dataset = invoke(
        "--config", str(config), "--dataset", str(dataset), "--cassette", cassette
    )
    both = invoke("--config", str(config), "--dataset", str(dataset), "--cases", str(SMOKE))
    neither = invoke("--config", str(config))
    record_alone = invoke("--config", str(config), "--cases", str(SMOKE), "--record")

    assert with_dataset.exit_code == 1
    assert "--cases" in with_dataset.output
    assert both.exit_code == neither.exit_code == 1
    assert "either --dataset or --cases" in both.output
    assert record_alone.exit_code == 1
    assert "--cassette" in record_alone.output
    assert not (tmp_path / "results").exists()


class Refusing:
    engine, engine_version, prompt_version = "mistral", "mistral-small-2603", "stance_v1@0"

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        raise ConfigurationError("Mistral refused the request (HTTP 401, unauthorized)")

    async def aclose(self) -> None:
        return None


# S10-T64
def test_a_configuration_error_stops_the_run_without_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = tmp_path / "datasets" / "v1"
    write_dev_split(dataset)
    config = write_config(tmp_path / "configs", "small", SMALL)
    monkeypatch.setattr("paroles.cli.eval.build_stance_classifier", lambda *_, **__: Refusing())

    done = invoke("--config", str(config), "--dataset", str(dataset))

    assert done.exit_code == 1
    assert "HTTP 401" in done.output
    assert not (tmp_path / "results").exists()


# S10-T65
def test_recording_a_cassette_needs_the_key_and_replaying_needs_none(tmp_path: Path) -> None:
    config = write_config(tmp_path / "configs", "small", SMALL)
    recorded_before = '{"request": {}, "response": {}}\n'
    kept = tmp_path / "kept.jsonl"
    kept.write_text(recorded_before, encoding="utf-8")
    empty = tmp_path / "empty.jsonl"

    record = invoke(
        "--config", str(config), "--cases", str(SMOKE), "--cassette", str(kept), "--record"
    )
    replay = invoke("--config", str(config), "--cases", str(SMOKE), "--cassette", str(empty))

    assert record.exit_code == 1
    assert "PAROLES_MISTRAL_API_KEY" in record.output
    assert kept.read_text(encoding="utf-8") == recorded_before  # a refused recording erases nothing
    assert replay.exit_code == 1  # no key asked for; the cassette holds no answer yet
    assert "PAROLES_MISTRAL_API_KEY" not in replay.output
    assert "re-record" in replay.output


class Counting:
    """Answers every case as nuanced and counts the calls."""

    engine, engine_version, prompt_version = "mistral", "mistral-small-2603", "stance_v1@0"

    def __init__(self) -> None:
        self.calls = 0

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        self.calls += 1
        result = StanceResult(
            label=StanceLabel.NUANCED, flags=(), confidence=0.5, evidence=Span(0, len(passage.text))
        )
        return StanceOutcome(result=result, error=None, usage=LlmUsage(cost_eur=0.001, attempts=1))

    async def aclose(self) -> None:
        return None


# S10-T91 (fourth round): a cassette run sends each request once, so its replay gives the figures
# of its recording; a live run warms up first.
def test_a_cassette_run_makes_no_warm_up_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = write_config(tmp_path / "configs", "small", SMALL)
    cases = len(SMOKE.read_text(encoding="utf-8").splitlines())
    built: list[Counting] = []

    def build(*_: object, **__: object) -> Counting:
        built.append(Counting())
        return built[-1]

    monkeypatch.setattr("paroles.cli.eval.build_stance_classifier", build)
    cassette = str(tmp_path / "unused.jsonl")

    replayed = invoke("--config", str(config), "--cases", str(SMOKE), "--cassette", cassette)
    live = invoke("--config", str(config), "--cases", str(SMOKE))

    assert replayed.exit_code == live.exit_code == 0, replayed.output + live.output
    assert [classifier.calls for classifier in built] == [cases, cases + 1]


# R13: a dev passage of a statement that the test split also holds is no prompt example.
def test_a_prompt_example_from_a_test_statement_is_refused(tmp_path: Path) -> None:
    dataset = tmp_path / "datasets" / "v1"
    write_dev_split(dataset)
    examples = StancePrompt.load(PROMPT, examples=True).examples
    quoted = examples.split("Passage : « ", 1)[1].split(" »", 1)[0]
    dev = read_jsonl(dataset / "dev.jsonl", JudgedItem)
    dev[0] = dev[0].model_copy(update={"text": quoted})
    tested = dev[1].model_copy(
        update={"item_id": "i-0000000000ff", "statement_id": dev[0].statement_id}
    )
    (dataset / "dev.jsonl").write_text("".join(dump_jsonl(dev)), encoding="utf-8")
    (dataset / "test.jsonl").write_text("".join(dump_jsonl([tested])), encoding="utf-8")
    config = write_config(tmp_path / "configs", "small", SMALL)
    zero = write_config(tmp_path / "configs", "zero", SMALL + "examples: false\n")

    refused = invoke("--config", str(config), "--dataset", str(dataset))
    without_examples = invoke("--config", str(zero), "--dataset", str(dataset))

    assert refused.exit_code == 1
    assert "prompt examples quote" in refused.output
    assert dev[0].item_id in refused.output
    assert "prompt examples quote" not in without_examples.output
