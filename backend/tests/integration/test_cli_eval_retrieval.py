# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval retrieval` from end to end, on the synthetic sitting (roadmap S09)."""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paroles.application.build_pool import BuildPool
from paroles.cli import eval as eval_cli
from paroles.cli.main import app as cli
from paroles.domain.eval_set import JudgedItem, Label, Relevance, dump_jsonl

pytestmark = pytest.mark.integration


# S09 T38
async def test_cli_eval_retrieval_on_dev_writes_result_and_leaderboard(
    uow_factory: Any,
    sitting: Any,
    commands_use_test_database: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    embedder = sitting.embedder
    commands_use_test_database.setattr(eval_cli, "load_embedder", lambda *_, **__: embedder)
    hypotheses = sitting.hypotheses(4)
    pool = await BuildPool(uow_factory, embedder, k=5).run(hypotheses, existing=(), seed=1)
    # Gold: the first candidate of each hypothesis is relevant, the others are not.
    first: set[str] = set()
    items = []
    for item in pool.items:
        relevant = item.hypothesis_id not in first
        first.add(item.hypothesis_id)
        gold = Label(relevance=Relevance.DIRECT, stance="supports") if relevant else None
        gold = gold or Label(relevance=Relevance.OFF_SUBJECT)
        items.append(JudgedItem.model_validate(item.model_dump() | {"gold": gold}))
    # Laid out like the repository: results go to evals/results by default (review fix E).
    dataset = tmp_path / "evals" / "datasets" / "v1"
    dataset.mkdir(parents=True)
    (dataset / "hypotheses.jsonl").write_text(
        "".join(dump_jsonl([*hypotheses, *sitting.hypotheses(6)[4:]])), encoding="utf-8"
    )
    (dataset / "dev.jsonl").write_text("".join(dump_jsonl(items)), encoding="utf-8")
    configs = tmp_path / "configs"
    configs.mkdir()
    config = configs / "hybrid-qwen3.yaml"
    config.write_text(
        "retriever: hybrid\nembedder: qwen3-embedding-0.6b\nks: [5, 10]\nresamples: 50\n",
        encoding="utf-8",
    )
    results = tmp_path / "evals" / "results"

    def run() -> Any:
        command = ["eval", "retrieval", "--config", str(config), "--dataset", str(dataset)]
        return CliRunner().invoke(cli, command)

    done = await asyncio.to_thread(run)

    assert done.exit_code == 0, done.output
    (written,) = results.glob("*.json")
    assert written.name.endswith("_v1-dev_hybrid-qwen3.json")
    result = json.loads(written.read_text(encoding="utf-8"))
    assert result["dataset"] == "v1"
    assert result["split"] == "dev"
    assert (
        result["split_sha256"] == hashlib.sha256((dataset / "dev.jsonl").read_bytes()).hexdigest()
    )
    assert result["systems"] == {"embedder": embedder.model_id}
    assert result["git_revision"] in written.name
    # Only the hypotheses of the split are searched.
    assert [h["hypothesis_id"] for h in result["report"]["per_hypothesis"]] == [
        h.id for h in hypotheses
    ]
    assert result["report"]["evaluated"] == 4
    board = (results / "LEADERBOARD.md").read_text(encoding="utf-8")
    assert f"[JSON]({written.name})" in board
    assert "Recall@5" in done.output or "recall@5" in done.output
    assert written.name in done.output
