# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real NLI baseline on two obvious cases (roadmap S10): the model loads and its classes map.

A wrong class order (entailment read as contradiction) would invert every label of the
baseline; this test catches it. Synthetic French, fictional speaker.
"""

import pytest

from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.domain.enums import StanceLabel
from paroles.domain.stance import StanceInput
from paroles.settings import Settings

pytestmark = pytest.mark.ml

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
HYPOTHESIS = "L'orateur veut fermer la piscine municipale."


# S10-T28
@pytest.mark.parametrize(
    ("passage", "label"),
    [
        ("Je veux fermer la piscine municipale à la fin de l'été.", StanceLabel.SUPPORTS),
        (
            "Je refuse de fermer la piscine municipale : elle restera ouverte.",
            StanceLabel.CONTRADICTS,
        ),
    ],
)
async def test_the_nli_model_finds_an_obvious_entailment_and_contradiction(
    passage: str, label: StanceLabel
) -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)
    classifier = NliStanceClassifier(revision=settings.nli_revision)

    outcome = await classifier.classify(HYPOTHESIS, StanceInput(text=passage))

    assert outcome.result is not None
    assert outcome.result.label is label
    assert outcome.result.confidence is not None
    assert outcome.result.confidence > 0.8
