# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance classifier of the MVP: a local NLI model (roadmap S10 and S32, ADR-0017, ADR-0030).

A natural language inference model reads the passage as the premise and the user's hypothesis
as the hypothesis, and gives the probabilities of entailment, neutral and contradiction;
:func:`paroles.domain.stance.nli_label` turns them into a label. The context is not read: the
model was trained on single premises. The evidence is the whole passage (the model points at
nothing); the confidence is the probability of the class that gave the label, none for
``nuanced``.

The model is mDeBERTa-v3 trained on XNLI and multilingual NLI data. It was the baseline of the
evaluation (S10); since ADR-0030 it classifies the passages of a search, on this machine: no
network call, nothing paid. Its weights are under the MIT licence, but part of its training data
is not licensed for commercial use: to settle before the site opens (legal checklist, item 24).
torch and transformers come with the ``ml`` extra and are imported when the model is first used,
at a pinned revision. The model reads one pair at a time: a search classifies several passages
at once, each in a thread, and the tokenizer of the model is not thread-safe.
"""

import asyncio
import threading
import time
from collections.abc import Callable
from typing import Any

from paroles.adapters.ml.transformers_embedder import resolve_device
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.stance import (
    NLI_MARGIN,
    NLI_OFF_TOPIC_AT,
    LlmUsage,
    Span,
    StanceInput,
    StanceOutcome,
    StanceResult,
    nli_label,
)

ENGINE = "nli"
REPOSITORY = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
MAX_TOKENS = 512
CLASSES = ("entailment", "neutral", "contradiction")
# The reason code of a passage the model failed on (an error of torch): it stays unclassified.
MODEL_ERROR = "model_error"

type Probabilities = Callable[[str, str], tuple[float, float, float]]


class NliStanceClassifier:
    """Args:
    probabilities: ``(premise, hypothesis) -> (entailment, neutral, contradiction)``; the
        pinned model by default, loaded on first use.
    clock: Seconds, to measure the latency of a call.
    """

    def __init__(
        self,
        *,
        revision: str,
        device: str = "cpu",
        max_tokens: int = MAX_TOKENS,
        off_topic_at: float = NLI_OFF_TOPIC_AT,
        margin: float = NLI_MARGIN,
        probabilities: Probabilities | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._revision = revision
        self._device = device
        self._max_tokens = max_tokens
        self._off_topic_at = off_topic_at
        self._margin = margin
        self._probabilities = probabilities or self._model_probabilities
        self._clock = clock
        self._lock = threading.Lock()
        self._reading = threading.Lock()
        self._loaded: tuple[Any, Any, Any, tuple[int, int, int]] | None = None

    @property
    def engine(self) -> str:
        return ENGINE

    @property
    def engine_version(self) -> str:
        return f"{REPOSITORY}@{self._revision}"

    @property
    def prompt_version(self) -> str:
        """The mapping from probabilities to labels, and its thresholds."""
        return f"nli-3way@off{self._off_topic_at}-margin{self._margin}"

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        """The label of the passage, or ``model_error`` when the model fails on it.

        Raises:
            ConfigurationError: If the model cannot be loaded (the ``ml`` extra, or its weights
                missing from the cache while the Hub is not asked: ``make models``).
        """
        started = self._clock()
        try:
            entailment, neutral, contradiction = await asyncio.to_thread(
                self._one_at_a_time, passage.text, hypothesis
            )
        except RuntimeError:
            latency = self._clock() - started
            return StanceOutcome(result=None, error=MODEL_ERROR, usage=LlmUsage(latency_s=latency))
        latency = self._clock() - started
        label = nli_label(
            entailment,
            neutral,
            contradiction,
            off_topic_at=self._off_topic_at,
            margin=self._margin,
        )
        confidence = {
            StanceLabel.SUPPORTS: entailment,
            StanceLabel.CONTRADICTS: contradiction,
            StanceLabel.OFF_TOPIC: neutral,
        }.get(label)
        evidence = None if label is StanceLabel.OFF_TOPIC else Span(0, len(passage.text))
        result = StanceResult(label=label, flags=(), confidence=confidence, evidence=evidence)
        return StanceOutcome(result=result, error=None, usage=LlmUsage(latency_s=latency))

    async def aclose(self) -> None:
        """Nothing to release."""

    def _one_at_a_time(self, premise: str, hypothesis: str) -> tuple[float, float, float]:
        with self._reading:
            return self._probabilities(premise, hypothesis)

    def _model_probabilities(self, premise: str, hypothesis: str) -> tuple[float, float, float]:
        import torch  # noqa: PLC0415 (optional dependency, loaded on first use)

        tokenizer, model, device, order = self._load()
        batch = tokenizer(
            premise,
            hypothesis,
            truncation="only_first",
            max_length=self._max_tokens,
            return_tensors="pt",
        ).to(device)
        with torch.inference_mode():
            probabilities = torch.softmax(model(**batch).logits[0].float(), dim=-1).cpu().tolist()
        entailment, neutral, contradiction = (float(probabilities[index]) for index in order)
        return entailment, neutral, contradiction

    def _load(self) -> tuple[Any, Any, Any, tuple[int, int, int]]:
        with self._lock:
            if self._loaded is None:
                self._loaded = self._load_once()
            return self._loaded

    def _load_once(self) -> tuple[Any, Any, Any, tuple[int, int, int]]:
        try:
            import torch  # noqa: PLC0415 (optional dependency, loaded on first use)
            import transformers  # noqa: PLC0415
        except ImportError as exc:
            raise ConfigurationError(
                "the NLI baseline needs the ml extra: uv sync --all-groups --extra ml"
            ) from exc
        try:
            device = torch.device(resolve_device(self._device, torch))
            tokenizer = transformers.AutoTokenizer.from_pretrained(
                REPOSITORY, revision=self._revision
            )
            model = transformers.AutoModelForSequenceClassification.from_pretrained(
                REPOSITORY,
                revision=self._revision,
                # Its configuration says float16, but mDeBERTa does not support it (model card).
                dtype=torch.float32,
                use_safetensors=True,
            )
            model.to(device).eval()
        except (OSError, RuntimeError) as exc:
            # Weights missing from the cache (HF_HUB_OFFLINE=1), or a device that cannot run it.
            raise ConfigurationError(
                f"the NLI model {REPOSITORY}@{self._revision} cannot be loaded on "
                f"{self._device}: download its weights with `make models` "
                "(paroles index warm-up), or check PAROLES_NLI_DEVICE"
            ) from exc
        # The class order is the model's own: read it from its configuration, never assume it.
        index = {str(name).lower(): int(i) for i, name in model.config.id2label.items()}
        if set(index) != set(CLASSES):
            raise ConfigurationError(f"unexpected NLI classes: {sorted(index)}")
        entailment, neutral, contradiction = (index[name] for name in CLASSES)
        return tokenizer, model, device, (entailment, neutral, contradiction)
