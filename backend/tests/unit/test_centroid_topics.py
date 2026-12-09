# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path
from typing import Any

import pytest

from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.sources.registry_files import load_topics
from paroles.domain.errors import ConfigurationError
from paroles.domain.topics import Taxonomy
from paroles.ports.topics import TopicInput

TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
ABOUT_PENSIONS = (
    "L'âge légal de départ à la retraite ne peut pas rester figé. Notre système par répartition "
    "repose sur les cotisations des salariés et les pensions versées aux retraités."
)
ABOUT_BOTH = (
    "Les retraités paient des frais bancaires sur leurs pensions : le découvert d'un retraité "
    "coûte des commissions d'intervention, et l'âge de départ à la retraite n'y change rien."
)
ABOUT_NOTHING = "La forêt domaniale sera replantée après la tempête de novembre."
THRESHOLD = 0.3


def _inputs(embedder: Any, *texts: str) -> list[TopicInput]:
    return [
        TopicInput(text, vector)
        for text, vector in zip(texts, embedder.embed_documents(texts), strict=True)
    ]


def test_a_passage_gets_the_topic_it_talks_about(hashing_embedder: Any) -> None:
    embedder = hashing_embedder()
    assigner = CentroidTopicAssigner(embedder, TAXONOMY, threshold=THRESHOLD)

    pensions, both, nothing = assigner.assign(
        _inputs(embedder, ABOUT_PENSIONS, ABOUT_BOTH, ABOUT_NOTHING)
    )

    assert [item.slug for item in pensions.assigned] == ["retraites"]
    assert {item.slug for item in both.assigned} == {"retraites", "banques"}  # several themes
    assert nothing.assigned == ()
    assert pensions.uncertain == both.uncertain == nothing.uncertain == ()  # no margin


def test_the_centroids_are_embedded_once_as_documents(hashing_embedder: Any) -> None:
    embedder = hashing_embedder()
    assigner = CentroidTopicAssigner(embedder, TAXONOMY, threshold=THRESHOLD)
    inputs = _inputs(embedder, ABOUT_PENSIONS)
    before = embedder.batches

    assert embedder.batches == before  # nothing is embedded until the first passage
    assigner.assign(inputs)
    assigner.assign(inputs)

    assert embedder.batches == before + 1  # every definition and example, in one batch


def test_an_assigner_refuses_what_it_cannot_score(hashing_embedder: Any) -> None:
    embedder = hashing_embedder()

    with pytest.raises(ConfigurationError, match="no topic"):
        CentroidTopicAssigner(embedder, Taxonomy(()), threshold=THRESHOLD)
    assigner = CentroidTopicAssigner(embedder, TAXONOMY, threshold=THRESHOLD)
    with pytest.raises(ConfigurationError, match="1024"):
        assigner.assign([TopicInput("un texte", [1.0, 0.0])])  # a vector of another model
