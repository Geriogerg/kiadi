# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path
from typing import Any

import pytest

from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.sources.registry_files import load_topics
from paroles.application.label_topics import LabelTopics
from paroles.domain.claims import LlmSystem
from paroles.domain.errors import ConfigurationError
from paroles.domain.topics import Decision, Taxonomy, TopicScore
from paroles.ports.topics import TopicInput

TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
PASSAGE = "Un passage dont deux thèmes sont trop près du seuil pour trancher."
# Sure of health; school and banks are within the margin, one on each side of the threshold.
DECISION = Decision(
    assigned=(TopicScore("sante", 0.7),),
    uncertain=(TopicScore("ecole", 0.52), TopicScore("banques", 0.47)),
)


def _labelling(hashing_embedder: Any, arbiter: Any = None, *, margin: float = 0.05) -> LabelTopics:
    assigner = CentroidTopicAssigner(hashing_embedder(), TAXONOMY, threshold=0.5, margin=margin)
    return LabelTopics(assigner, arbiter)


async def test_the_arbiter_sees_only_the_topics_within_the_margin(
    hashing_embedder: Any, scripted_arbiter: Any
) -> None:
    arbiter = scripted_arbiter({PASSAGE: frozenset({"banques"})})
    labelling = _labelling(hashing_embedder, arbiter)

    sure = await labelling.settle(PASSAGE, Decision(assigned=(TopicScore("sante", 0.7),)))
    settled = await labelling.settle(PASSAGE, DECISION)

    # A passage with nothing uncertain is never sent; the other one with its two themes only.
    assert arbiter.calls == [(PASSAGE, ("ecole", "banques"))]
    assert (sure.usage, sure.error) == (None, None)
    assert [(label.slug, label.arbitrated) for label in sure.labels] == [("sante", False)]
    # The arbiter's answer replaces the threshold: banks (under it) kept, school (over) dropped.
    assert [(label.slug, label.arbitrated) for label in settled.labels] == [
        ("sante", False),
        ("banques", True),
    ]
    assert settled.usage is not None
    assert settled.usage.cost_eur > 0
    assert labelling.needs_arbiter(DECISION)
    assert not labelling.needs_arbiter(Decision(assigned=(TopicScore("sante", 0.7),)))


async def test_without_an_arbiter_the_threshold_decides(hashing_embedder: Any) -> None:
    labelling = _labelling(hashing_embedder)

    settled = await labelling.settle(PASSAGE, DECISION)

    assert [(label.slug, label.arbitrated) for label in settled.labels] == [
        ("sante", False),
        ("ecole", False),
    ]
    assert not labelling.needs_arbiter(DECISION)
    # The method names no margin: without an arbiter it decides nothing.
    assert (labelling.method.margin, labelling.method.arbiter) == (0.0, None)
    assert labelling.method.taxonomy_version == TAXONOMY.version
    assert labelling.method.embedding_model == "test/hashing@1"


async def test_an_arbiter_error_keeps_the_similarity_decision(
    hashing_embedder: Any, scripted_arbiter: Any
) -> None:
    labelling = _labelling(hashing_embedder, scripted_arbiter({PASSAGE: "unreachable"}))

    settled = await labelling.settle(PASSAGE, DECISION)

    assert [(label.slug, label.arbitrated) for label in settled.labels] == [
        ("sante", False),
        ("ecole", False),
    ]
    assert settled.error == "unreachable"
    assert settled.usage is not None  # the failed call was paid for


async def test_an_answer_outside_the_candidates_is_refused(
    hashing_embedder: Any, scripted_arbiter: Any
) -> None:
    labelling = _labelling(hashing_embedder, scripted_arbiter({PASSAGE: frozenset({"sante"})}))

    settled = await labelling.settle(PASSAGE, DECISION)

    # Health was not offered: the answer is not trusted, similarity decides.
    assert settled.error == "outside_candidates"
    assert [(label.slug, label.arbitrated) for label in settled.labels] == [
        ("sante", False),
        ("ecole", False),
    ]


def test_the_method_names_the_arbiter_and_its_margin(
    hashing_embedder: Any, scripted_arbiter: Any
) -> None:
    labelling = _labelling(hashing_embedder, scripted_arbiter())

    assert labelling.method.margin == 0.05
    assert labelling.method.arbiter == LlmSystem("scripted", "scripted-1", "topics_test@1")
    assert labelling.method.version != _labelling(hashing_embedder).method.version
    with pytest.raises(ConfigurationError, match="margin"):
        _labelling(hashing_embedder, scripted_arbiter(), margin=0.0)


def test_decide_reads_the_stored_vectors(hashing_embedder: Any) -> None:
    embedder = hashing_embedder()
    labelling = LabelTopics(CentroidTopicAssigner(embedder, TAXONOMY, threshold=0.3))
    text = "Reculer l'âge de départ à la retraite sauverait les pensions des retraités."

    (decision,) = labelling.decide([TopicInput(text, embedder.embed_documents([text])[0])])

    assert [item.slug for item in decision.assigned] == ["retraites"]
