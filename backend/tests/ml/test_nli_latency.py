# SPDX-License-Identifier: AGPL-3.0-or-later
"""Acceptance criterion of S32: the NLI model classifies the 20 passages of a search within the
targets of S11 (first result in 4 s, all of it in 15 s), on the CPU of the machine that runs it.

The stream classifies its passages by batches of 5 (PAROLES_CLAIM_BATCH_SIZE) and sends a batch
when it ends; the passages of a batch are asked for at once, and the model reads them one at a
time. Retrieval comes before (an embedded query under 400 ms, S07, and the database): the
classification keeps half a second of each target for it. Synthetic passages of a fictional
speaker, of the length of real ones (150 to 250 words).
"""

import asyncio
import time

import pytest

from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.domain.stance import StanceInput
from paroles.settings import Settings

pytestmark = pytest.mark.ml

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
HYPOTHESIS = "Il faut repousser l'âge de départ à la retraite"
BATCH = 5
FIRST_BATCH_S = 3.5
ALL_S = 14.5
SENTENCES = [
    "Mes chers collègues, le texte qui nous est soumis aujourd'hui touche au cœur de notre "
    "pacte social.",
    "Repousser l'âge de départ à la retraite, c'est demander aux salariés les plus exposés de"
    " payer seuls l'effort.",
    "Nous avons entendu les syndicats, les employeurs et les caisses, et leurs chiffres ne "
    "disent pas la même chose.",
    "Le conseil d'orientation des retraites prévoit un déficit modéré, qui ne justifie pas "
    "une telle précipitation.",
    "Je défends pour ma part un allongement progressif de la durée de cotisation, assorti de "
    "mesures pour les carrières longues.",
    "Les métiers pénibles, les aides à domicile, les ouvriers du bâtiment ne peuvent pas "
    "travailler deux années de plus.",
    "Le gouvernement nous dit que c'est la seule voie ; nous pensons qu'il en existe "
    "d'autres, plus justes.",
    "Une hausse des cotisations patronales, même limitée, rapporterait davantage que le recul"
    " de l'âge légal.",
    "Il faut aussi regarder l'emploi des seniors : à soixante ans, un salarié sur trois n'est"
    " plus en emploi.",
    "Reculer l'âge sans agir sur l'emploi des seniors reviendrait à transférer la charge vers"
    " l'assurance chômage.",
    "Notre groupe votera contre cet article, et nous proposerons par amendement une "
    "conférence de financement.",
    "Je rappelle enfin que les femmes, aux carrières plus heurtées, seraient les premières "
    "pénalisées par ce report.",
]


def passages(count: int = 20) -> list[StanceInput]:
    """``count`` distinct passages of 9 to 12 sentences each, taken in turn from the pool."""
    found = []
    for n in range(count):
        length = 9 + n % 4
        found.append(
            StanceInput(text=" ".join(SENTENCES[(n + i) % len(SENTENCES)] for i in range(length)))
        )
    return found


async def stream(classifier: NliStanceClassifier) -> tuple[float, float]:
    """Seconds until the first batch is classified, and until all of them are."""
    texts = passages()
    started = time.perf_counter()
    first = None
    for start in range(0, len(texts), BATCH):
        batch = texts[start : start + BATCH]
        outcomes = await asyncio.gather(*(classifier.classify(HYPOTHESIS, p) for p in batch))
        assert all(outcome.result is not None for outcome in outcomes)
        if first is None:
            first = time.perf_counter() - started
    assert first is not None
    return first, time.perf_counter() - started


# S32-M2
async def test_twenty_passages_are_classified_within_the_targets_on_cpu() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)
    classifier = NliStanceClassifier(revision=settings.nli_revision, device="cpu")
    await classifier.classify(HYPOTHESIS, passages(1)[0])  # the model loads once per process

    first, total = await stream(classifier)

    assert first < FIRST_BATCH_S, f"first batch {first:.2f} s"
    assert total < ALL_S, f"20 passages {total:.2f} s"
