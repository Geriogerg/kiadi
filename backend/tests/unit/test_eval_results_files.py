# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files of the evaluations: configs, results, leaderboard, revision (roadmap S09, S10)."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paroles.adapters.eval_results import (
    git_revision,
    read_results,
    read_retrieval_config,
    read_stance_config,
    read_thresholds,
    read_topics_config,
    read_verification_config,
    result_file_name,
    write_leaderboard,
    write_result,
)
from paroles.adapters.ml.embedders import EMBEDDERS
from paroles.adapters.ml.rerankers import RERANKERS
from paroles.domain.eval_retrieval import (
    Interval,
    RetrievalConfig,
    RetrievalMetrics,
    RetrievalResult,
    Retriever,
)
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_stance import (
    Bound,
    Classifier,
    Measure,
    StanceConfig,
    StanceEvalResult,
    StanceMetrics,
)
from paroles.settings import Settings

CONFIGS = Path(__file__).resolve().parents[3] / "evals" / "configs"


def a_result(
    name: str = "hybrid-qwen3",
    revision: str = "abc1234",
    *,
    split: str = "dev",
    dataset: str = "v1",
) -> RetrievalResult:
    interval = Interval(value=0.5, low=0.4, high=0.6)
    return RetrievalResult(
        config=RetrievalConfig(name=name, retriever="hybrid", embedder="qwen3-embedding-0.6b"),
        dataset=dataset,
        split=split,  # type: ignore[arg-type]  # a literal checked by pydantic
        split_sha256="a" * 64,
        git_revision=revision,
        run_at=datetime(2027, 1, 10, 14, 30, tzinfo=UTC),
        systems={"embedder": "Qwen/Qwen3-Embedding-0.6B@97b0c614"},
        report=RetrievalMetrics(
            hypotheses=1,
            evaluated=1,
            without_relevant=(),
            metrics={"ndcg@10": interval, "recall@20": interval},
            latency_ms={"p50": interval, "p95": interval},
            per_hypothesis=(),
        ),
    )


# T31
def test_config_yaml_is_read_named_after_its_file_and_bad_keys_named(tmp_path: Path) -> None:
    good = tmp_path / "hybrid-bge.yaml"
    good.write_text(
        "retriever: hybrid\nembedder: bge-m3\nreranker: bge-reranker-v2-m3\nks: [20, 5]\n",
        encoding="utf-8",
    )
    bad = tmp_path / "bad.yaml"
    bad.write_text("retriever: hybrid\nembeder: bge-m3\n", encoding="utf-8")
    not_a_mapping = tmp_path / "list.yaml"
    not_a_mapping.write_text("- hybrid\n", encoding="utf-8")

    config = read_retrieval_config(good)

    assert config.name == "hybrid-bge"
    assert config.retriever is Retriever.HYBRID
    assert config.ks == (5, 20)
    with pytest.raises(EvalSetError, match=r"bad\.yaml.*embeder"):
        read_retrieval_config(bad)
    with pytest.raises(EvalSetError, match=r"list\.yaml"):
        read_retrieval_config(not_a_mapping)
    with pytest.raises(EvalSetError, match=r"x\.yaml"):
        read_retrieval_config(tmp_path / "x.yaml")  # absent
    named = tmp_path / "named.yaml"
    named.write_text("name: other\nretriever: lexical\n", encoding="utf-8")
    with pytest.raises(EvalSetError, match="name"):
        read_retrieval_config(named)  # the file name is the name


# T32
def test_result_json_is_named_date_revision_config_and_reads_back(tmp_path: Path) -> None:
    result = a_result()

    path = write_result(tmp_path / "results", result)

    assert result_file_name(result) == "2027-01-10_abc1234_v1-dev_hybrid-qwen3.json"
    assert path == tmp_path / "results" / "2027-01-10_abc1234_v1-dev_hybrid-qwen3.json"
    assert path.read_text(encoding="utf-8").endswith("}\n")
    assert read_results(tmp_path / "results") == {path.name: result}
    assert read_results(tmp_path / "absent") == {}


# Review fix A
def test_dev_and_test_results_of_one_config_never_share_a_file(tmp_path: Path) -> None:
    runs = [a_result(), a_result(split="test"), a_result(dataset="v2")]

    paths = [write_result(tmp_path, run) for run in runs]

    assert len(set(paths)) == 3
    assert read_results(tmp_path) == {path.name: run for path, run in zip(paths, runs, strict=True)}


# T33
def test_a_malformed_result_file_is_named(tmp_path: Path) -> None:
    (tmp_path / "2027-01-10_abc1234_x.json").write_text("{", encoding="utf-8")
    (tmp_path / "2027-01-11_abc1234_y.json").write_text('{"task": "retrieval"}', encoding="utf-8")

    with pytest.raises(EvalSetError) as error:
        read_results(tmp_path)

    assert "2027-01-10_abc1234_x.json" in str(error.value)
    assert "2027-01-11_abc1234_y.json" in str(error.value)


def test_leaderboard_is_written_next_to_the_results(tmp_path: Path) -> None:
    write_result(tmp_path, a_result())

    path = write_leaderboard(tmp_path)

    assert path == tmp_path / "LEADERBOARD.md"
    page = path.read_text(encoding="utf-8")
    assert "[JSON](2027-01-10_abc1234_v1-dev_hybrid-qwen3.json)" in page
    assert "LEADERBOARD.md" not in read_results(tmp_path)


# T34
def test_git_revision_is_marked_dirty_with_uncommitted_changes(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(  # noqa: S603 (fixed arguments)
            ["git", "-C", str(tmp_path), *args],  # noqa: S607 (git from PATH, as in CI)
            check=True,
            capture_output=True,
        )

    assert git_revision(tmp_path) == "unknown"  # not a repository
    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    git("add", "a.txt")
    git("commit", "-q", "-m", "first")
    clean = git_revision(tmp_path)

    (tmp_path / "untracked.txt").write_text("ignored", encoding="utf-8")
    assert git_revision(tmp_path) == clean
    (tmp_path / "a.txt").write_text("2", encoding="utf-8")

    assert len(clean) == 7
    assert all(c in "0123456789abcdef" for c in clean)
    assert git_revision(tmp_path) == f"{clean}-dirty"


# Review fix B
def test_git_revision_ignores_changes_to_the_results_folder(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(  # noqa: S603 (fixed arguments)
            ["git", "-C", str(tmp_path), *args],  # noqa: S607 (git from PATH, as in CI)
            check=True,
            capture_output=True,
        )

    results = tmp_path / "evals" / "results"
    results.mkdir(parents=True)
    (results / "LEADERBOARD.md").write_text("# 1\n", encoding="utf-8")
    (tmp_path / "code.py").write_text("x = 1\n", encoding="utf-8")
    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    git("add", ".")
    git("commit", "-q", "-m", "first")
    clean = git_revision(tmp_path, ignore=results)

    (results / "LEADERBOARD.md").write_text("# 2\n", encoding="utf-8")  # a run rewrote it
    assert git_revision(tmp_path, ignore=results) == clean
    assert git_revision(tmp_path / "evals", ignore=results) == clean  # from a subfolder
    assert git_revision(tmp_path) == f"{clean}-dirty"
    (tmp_path / "code.py").write_text("x = 2\n", encoding="utf-8")
    assert git_revision(tmp_path, ignore=results) == f"{clean}-dirty"


# T35
def test_every_config_in_evals_configs_is_valid() -> None:
    configs = {path.stem: read_retrieval_config(path) for path in sorted(CONFIGS.glob("*.yaml"))}

    assert len(configs) == 6
    assert {c.retriever for c in configs.values()} == set(Retriever)
    assert {c.embedder for c in configs.values()} - {None} == set(EMBEDDERS)
    assert {c.reranker for c in configs.values()} - {None} == set(RERANKERS)
    for config in configs.values():
        assert config.ks == (5, 10, 20, 50)


def a_stance_result(name: str = "mistral-small") -> StanceEvalResult:
    measure = Measure(value=0.7, low=0.6, high=0.8)
    return StanceEvalResult(
        config=StanceConfig(name=name, classifier="majority", majority_label="nuanced"),
        dataset="v1",
        split="dev",
        split_sha256="a" * 64,
        git_revision="abc1234",
        run_at=datetime(2027, 1, 10, 15, 0, tzinfo=UTC),
        systems={"engine": "majority", "engine_version": "majority@1", "prompt_version": "x"},
        report=StanceMetrics(
            cases=1,
            hypotheses=1,
            errors=0,
            metrics={"macro_f1": measure},
            per_class={},
            confusion={},
            flags={},
            cost_eur=0.0,
            cost_per_search_eur=0.0,
            latency_ms={"p95": measure},
            per_case=(),
        ),
    )


# S10-T43
def test_results_of_both_tasks_are_written_read_back_and_ranked(tmp_path: Path) -> None:
    write_result(tmp_path, a_result())
    stance_path = write_result(tmp_path, a_stance_result())

    results = read_results(tmp_path)
    page = write_leaderboard(tmp_path).read_text(encoding="utf-8")

    assert stance_path.name == "2027-01-10_abc1234_v1-dev_mistral-small.json"
    assert results[stance_path.name] == a_stance_result()
    assert {type(result) for result in results.values()} == {RetrievalResult, StanceEvalResult}
    assert "### Recherche" in page
    assert "### Position" in page


def test_a_stance_config_is_read_named_after_its_file_and_bad_keys_named(
    tmp_path: Path,
) -> None:
    good = tmp_path / "mistral-small-fewshot.yaml"
    good.write_text(
        "classifier: mistral\nmodel: mistral-small-2603\n"
        "prices: {input_eur_per_mtok: 0.17, output_eur_per_mtok: 0.66}\n",
        encoding="utf-8",
    )
    bad = tmp_path / "small-alias.yaml"
    bad.write_text("classifier: mistral\nmodel: mistral-small-latest\n", encoding="utf-8")

    assert read_stance_config(good).name == "mistral-small-fewshot"
    with pytest.raises(EvalSetError, match=r"small-alias\.yaml: .*model"):
        read_stance_config(bad)


# S10-T44
def test_the_committed_stance_configs_are_the_five_systems_of_the_evaluation() -> None:
    configs = {p.stem: read_stance_config(p) for p in sorted((CONFIGS / "stance").glob("*.yaml"))}

    assert sorted(configs) == [
        "majority",
        "mistral-large",
        "mistral-small-fewshot",
        "mistral-small-zero",
        "nli",
    ]
    assert {c.classifier for c in configs.values()} == set(Classifier)
    small = configs["mistral-small-fewshot"]
    assert (small.model, small.examples) == ("mistral-small-2603", True)
    assert (configs["mistral-small-zero"].examples, configs["mistral-large"].examples) == (
        False,
        True,
    )
    assert configs["mistral-large"].reasoning_effort != "none"
    assert all(c.min_confidence is None for c in configs.values())


THRESHOLDS = CONFIGS.parent / "thresholds.yaml"


# S10-T66 (the bounds, written before any recording)
def test_the_thresholds_file_holds_the_stance_gate_of_the_roadmap(tmp_path: Path) -> None:
    gate = read_thresholds(THRESHOLDS)["stance"]

    assert gate == {
        "macro_f1": Bound(min=0.70),
        "critical_flip_rate": Bound(max=0.03),
    }
    bad = tmp_path / "thresholds.yaml"
    bad.write_text("stance:\n  macro_f1: {}\n", encoding="utf-8")
    with pytest.raises(EvalSetError, match=r"thresholds\.yaml: .*macro_f1"):
        read_thresholds(bad)


# S14 (the two systems of the themes, and the bound of the roadmap)
def test_the_committed_topics_configs_and_their_bound() -> None:
    configs = {p.stem: read_topics_config(p) for p in sorted((CONFIGS / "topics").glob("*.yaml"))}

    assert sorted(configs) == ["centroid", "centroid-arbiter"]
    assert {c.embedder for c in configs.values()} == {"qwen3-embedding-0.6b"}
    assert (configs["centroid"].arbiter, configs["centroid"].margin) == (False, 0.0)
    assert configs["centroid-arbiter"].arbiter
    assert configs["centroid-arbiter"].margin > 0
    assert configs["centroid-arbiter"].threshold == configs["centroid"].threshold
    # What is measured is what `paroles topics assign` does by default. Provisional values,
    # read from the scores of the dev corpus (docs/ops/eval-topics.md), to tune at S08b.
    defaults = Settings.model_fields
    assert configs["centroid"].threshold == defaults["topic_threshold"].default == 0.55
    assert configs["centroid-arbiter"].margin == defaults["topic_margin"].default == 0.05
    assert read_thresholds(THRESHOLDS)["topics"] == {"micro_f1": Bound(min=0.75)}


# S21 (the verification system and its gate, ADR-0034 point 20, written before any run)
def test_the_committed_verification_config_and_its_gate() -> None:
    configs = {
        p.stem: read_verification_config(p)
        for p in sorted((CONFIGS / "verification").glob("*.yaml"))
    }

    assert sorted(configs) == ["verbatim"]
    assert configs["verbatim"].method == "verbatim"
    assert read_thresholds(THRESHOLDS)["verification"] == {
        "false_positive_rate": Bound(max=0.01),
        "in_scope_recall": Bound(min=0.90),
    }
