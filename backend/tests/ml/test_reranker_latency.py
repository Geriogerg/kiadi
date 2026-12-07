# SPDX-License-Identifier: AGPL-3.0-or-later
"""An early reading of the S09 bar: 50 passages reranked in under 3 s (p95) on a CPU.

The criterion itself is measured by ``paroles eval retrieval`` on the real hypotheses (S08b);
this test only tells early whether a reranker can meet it on the machine that runs it.
Synthetic passages of 60 to 150 words (``tests/fixtures/search``).

Neither reranker meets it yet (7 December 2026, the maintainer's laptop, quiet machine): the
test is an expected failure, and reports an unexpected pass once a speed-up gets under 3 s.
"""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from paroles.adapters.ml.rerankers import load_reranker
from paroles.domain.ir_metrics import percentile
from paroles.settings import Settings

pytestmark = pytest.mark.ml

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
CORPUS = Path(__file__).resolve().parents[1] / "fixtures" / "search" / "corpus.jsonl"
QUERIES = [
    "Il faut repousser l'âge de départ à la retraite",
    "Les centrales nucléaires sont indispensables pour notre énergie",
    "Les loyers sont trop chers, il faut plus de logements sociaux",
]
RUNS = 6


@pytest.mark.xfail(
    strict=False,
    reason="measured on 2026-12-07 on the maintainer's laptop (CPU, float32, batches of 16): "
    "p95 4.43 s for bge-reranker-v2-m3 and 12.78 s for qwen3-reranker-0.6b; speed-ups to try "
    "before S08b in docs/05-roadmap.md (S09)",
)
@pytest.mark.parametrize("name", ["bge-reranker-v2-m3", "qwen3-reranker-0.6b"])
def test_fifty_passages_are_reranked_in_under_3_s_at_p95_on_cpu(name: str) -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]  # _env_file: a pydantic-settings init option
    reranker: Any = load_reranker(settings, name=name, device="cpu")
    lines = CORPUS.read_text(encoding="utf-8").splitlines()
    passages = [json.loads(line)["text"] for line in lines][:50]
    reranker.score(QUERIES[0], passages[:4])  # warm-up: the model loads

    timings = []
    for run in range(RUNS):
        start = time.perf_counter()
        reranker.score(QUERIES[run % len(QUERIES)], passages)
        timings.append(time.perf_counter() - start)

    p95 = percentile(timings, 95)
    print(f"{name}: p50 {percentile(timings, 50):.2f} s, p95 {p95:.2f} s")  # noqa: T201
    assert p95 < 3.0, f"p95 {p95:.2f} s over {RUNS} runs of 50 passages"
