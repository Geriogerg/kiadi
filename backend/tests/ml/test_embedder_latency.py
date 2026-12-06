# SPDX-License-Identifier: AGPL-3.0-or-later
"""Acceptance criterion of S07: a query is embedded in under 400 ms on a CPU.

Measured on the machine that runs it (the maintainer's laptop); the VPS is measured in S17.
"""

import statistics
import time
from typing import Any

import pytest

pytestmark = pytest.mark.ml

HYPOTHESES = [
    "Il faut repousser l'âge de départ à la retraite",
    "Les centrales nucléaires sont indispensables pour notre indépendance énergétique",
    "Les loyers sont trop chers et il faut construire davantage de logements sociaux",
    "Le budget de la défense doit augmenter chaque année jusqu'à la fin de la décennie",
]


@pytest.mark.parametrize("name", ["qwen3-embedding-0.6b", "bge-m3"])
def test_a_query_is_embedded_in_under_400_ms_on_cpu(embedder_named: Any, name: str) -> None:
    embedder = embedder_named(name, device="cpu")
    for hypothesis in HYPOTHESES:  # warm-up: the model loads, the first calls are slower
        embedder.embed_query(hypothesis)

    timings = []
    for run in range(20):
        start = time.perf_counter()
        embedder.embed_query(HYPOTHESES[run % len(HYPOTHESES)])
        timings.append(time.perf_counter() - start)

    median = statistics.median(timings)
    assert median < 0.4, f"median {median * 1000:.0f} ms, max {max(timings) * 1000:.0f} ms"
