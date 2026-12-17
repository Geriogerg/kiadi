# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gate of the quote checks on the dev half of ``verification_text_v1`` (S21, ADR-0034
point 20).

``evals/thresholds.yaml`` bounds the false positive rate and the in-scope recall; this test holds
them at every change, on the dev half only (the test half is read once, at the end of S21). And
whatever the bound, no case that is not the person's words as they are may pass.
"""

from pathlib import Path

from paroles.adapters.eval_files import DEV, read_jsonl
from paroles.adapters.eval_results import read_thresholds
from paroles.adapters.web.extraction import InProcessReader
from paroles.application.evaluate_verification import evaluate_verification
from paroles.domain.eval_stance import check_bounds
from paroles.domain.eval_verification import VerificationPage, measure_verification

ROOT = Path(__file__).resolve().parents[2].parent
DATASET = ROOT / "evals" / "datasets" / "verification_text_v1"
THRESHOLDS = ROOT / "evals" / "thresholds.yaml"


def test_the_checks_meet_their_gate_on_the_dev_half() -> None:
    pages = read_jsonl(DATASET / DEV, VerificationPage)
    checked = evaluate_verification(InProcessReader(), pages)

    report = measure_verification([(item.case, item.outcome) for item in checked])

    assert report.cases > 0
    assert check_bounds(report.metrics, read_thresholds(THRESHOLDS)["verification"]) == []
    assert report.false_positives == ()
