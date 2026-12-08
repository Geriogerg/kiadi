# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calls the real Mistral API (roadmap R06): one classification and one summary, paid.

Never runs in CI: select it with ``-m live``, with ``PAROLES_MISTRAL_API_KEY`` in ``.env`` and
the console's data-usage setting turned off first (docs/ops/eval-stance.md). Cost: well under
one cent. The cases are synthetic smoke cases (``tests/fixtures/stance/smoke.jsonl``): fictional
speakers, invented words. If Mistral refuses a request, the test fails with the reason code:
read it, do not guess parameters.
"""

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from paroles.adapters.ml.mistral_stance import mistral_stance
from paroles.adapters.ml.mistral_summary import mistral_summary
from paroles.domain.enums import StanceLabel
from paroles.domain.ids import PassageId
from paroles.domain.stance import StanceInput
from paroles.domain.summary import SummaryPassage
from paroles.settings import Settings

pytestmark = pytest.mark.live

SMOKE = Path(__file__).resolve().parents[1] / "fixtures" / "stance" / "smoke.jsonl"
# The most one of these calls may cost: a call well above it means a wrong price or a loop.
MAX_COST_EUR = 0.01


def smoke_cases(*case_ids: str) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in SMOKE.read_text("utf-8").splitlines() if line.strip()]
    found = {case["case_id"]: case for case in cases}
    return [found[case_id] for case_id in case_ids]


def live_settings() -> Settings:
    settings = Settings()
    if settings.mistral_api_key is None:
        pytest.skip("PAROLES_MISTRAL_API_KEY is not set (.env)")
    return settings


async def test_mistral_classifies_one_case() -> None:
    (case,) = smoke_cases("smoke-01")
    classifier = mistral_stance(live_settings())
    try:
        outcome = await classifier.classify(case["hypothesis"], StanceInput(text=case["passage"]))
    finally:
        await classifier.aclose()

    assert outcome.error is None, f"Mistral refused or failed: {outcome.error}"
    assert outcome.result is not None
    assert outcome.result.label is StanceLabel(case["gold"])
    assert outcome.result.evidence is not None  # its words, located in the passage
    assert 0 < outcome.usage.cost_eur < MAX_COST_EUR


async def test_mistral_writes_one_summary() -> None:
    cases = smoke_cases("smoke-01", "smoke-02")  # one for, one against: same hypothesis
    passages = [
        SummaryPassage(PassageId(uuid4()), case["passage"], StanceLabel(case["gold"]))
        for case in cases
    ]
    writer = mistral_summary(live_settings())
    try:
        outcome = await writer.write(cases[0]["hypothesis"], passages)
    finally:
        await writer.aclose()

    assert outcome.error is None, f"Mistral refused or failed: {outcome.error}"
    assert outcome.summary is not None
    assert outcome.summary.sentences  # each one checked: cites a passage, quotes verbatim
    cited = {
        passage_id for sentence in outcome.summary.sentences for passage_id in sentence.passage_ids
    }
    assert cited <= {passage.passage_id for passage in passages}
    assert 0 < outcome.usage.cost_eur < MAX_COST_EUR
