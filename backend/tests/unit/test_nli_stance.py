# SPDX-License-Identifier: AGPL-3.0-or-later
"""The NLI baseline of the stance evaluation without its model (roadmap S10, ADR-0017)."""

import asyncio
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.stance import LlmUsage, Span, StanceInput

REVISION = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
HYPOTHESIS = "L'orateur veut replanter la forêt"
PASSAGE = StanceInput(
    text="Nous replanterons la forêt domaniale.", context_before=("Le président : La parole.",)
)
WHOLE = Span(0, len(PASSAGE.text))


class Clock:
    def __init__(self) -> None:
        self.now = 10.0

    def __call__(self) -> float:
        self.now += 0.25
        return self.now


# S10-T26
@pytest.mark.parametrize(
    ("probabilities", "label", "evidence", "confidence"),
    [
        ((0.8, 0.15, 0.05), StanceLabel.SUPPORTS, WHOLE, 0.8),
        ((0.05, 0.25, 0.7), StanceLabel.CONTRADICTS, WHOLE, 0.7),
        ((0.4, 0.25, 0.35), StanceLabel.NUANCED, WHOLE, None),
        ((0.2, 0.7, 0.1), StanceLabel.OFF_TOPIC, None, 0.7),
    ],
)
async def test_nli_labels_the_passage_alone_from_the_model_probabilities(
    probabilities: tuple[float, float, float],
    label: StanceLabel,
    evidence: Span | None,
    confidence: float | None,
) -> None:
    read: list[tuple[str, str]] = []

    def model(premise: str, hypothesis: str) -> tuple[float, float, float]:
        read.append((premise, hypothesis))
        return probabilities

    classifier = NliStanceClassifier(
        revision=REVISION, off_topic_at=0.5, margin=0.1, probabilities=model, clock=Clock()
    )

    outcome = await classifier.classify(HYPOTHESIS, PASSAGE)

    assert read == [(PASSAGE.text, HYPOTHESIS)]
    assert outcome.result is not None
    assert outcome.result.label is label
    assert outcome.result.evidence == evidence
    assert outcome.result.confidence == confidence
    assert outcome.usage == LlmUsage(latency_s=0.25)
    assert classifier.engine == "nli"
    assert classifier.engine_version == (
        f"MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7@{REVISION}"
    )
    assert classifier.prompt_version == "nli-3way@off0.5-margin0.1"


# S10-T27
def test_building_the_nli_classifier_neither_loads_its_model_nor_imports_torch() -> None:
    code = (
        "import sys\n"
        "from paroles.adapters.ml.nli_stance import NliStanceClassifier\n"
        f"classifier = NliStanceClassifier(revision={REVISION!r})\n"
        "print(classifier.engine_version, classifier.prompt_version)\n"
        "print('torch' in sys.modules, 'transformers' in sys.modules)\n"
    )
    result = subprocess.run(  # noqa: S603 (our own interpreter and code)
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.split() == [
        f"MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7@{REVISION}",
        "nli-3way@off0.5-margin0.2",
        "False",
        "False",
    ]


# S32-T2: a search classifies its passages several at once, each in a thread; the tokenizer of
# the model is not thread-safe ("Already borrowed"), so the model reads one pair at a time.
async def test_calls_to_the_model_run_one_at_a_time() -> None:
    lock = threading.Lock()
    in_flight, most = 0, 0

    def model(premise: str, hypothesis: str) -> tuple[float, float, float]:
        nonlocal in_flight, most
        with lock:
            in_flight += 1
            most = max(most, in_flight)
        time.sleep(0.02)  # a forward pass takes time: the other threads would come in
        with lock:
            in_flight -= 1
        return 0.8, 0.1, 0.1

    classifier = NliStanceClassifier(revision=REVISION, probabilities=model)

    outcomes = await asyncio.gather(*(classifier.classify(HYPOTHESIS, PASSAGE) for _ in range(5)))

    assert all(outcome.result is not None for outcome in outcomes)
    assert most == 1


# S32 review: `make api` reads the weights from the cache only (HF_HUB_OFFLINE=1). Weights missing
# from it stop the search with a ConfigurationError (the stream says "classifier_refused"), not
# with an error of the library that ends the stream as "internal".
async def test_weights_missing_from_the_cache_stop_the_classification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(*_: Any, **__: Any) -> Any:
        raise OSError("We couldn't connect to 'https://huggingface.co' to load the files")

    auto = SimpleNamespace(from_pretrained=missing)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(device=str, float32="float32"))
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(AutoTokenizer=auto, AutoModelForSequenceClassification=auto),
    )
    classifier = NliStanceClassifier(revision=REVISION)

    with pytest.raises(ConfigurationError, match="make models"):
        await classifier.classify(HYPOTHESIS, PASSAGE)


# S32 review: an error of the model on one passage leaves that passage unclassified; the other
# passages of the search are still classified.
async def test_an_error_of_the_model_on_a_passage_leaves_it_unclassified() -> None:
    def failing(premise: str, hypothesis: str) -> tuple[float, float, float]:
        raise RuntimeError("MPS backend out of memory")

    classifier = NliStanceClassifier(revision=REVISION, probabilities=failing, clock=Clock())

    outcome = await classifier.classify(HYPOTHESIS, PASSAGE)

    assert outcome.result is None
    assert outcome.error == "model_error"
    assert outcome.usage == LlmUsage(latency_s=0.25)
