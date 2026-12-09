# SPDX-License-Identifier: AGPL-3.0-or-later
from dataclasses import replace

import pytest

from paroles.domain.claims import LlmSystem
from paroles.domain.errors import InvariantViolationError
from paroles.domain.registry import RegistryTopic
from paroles.domain.topics import (
    Taxonomy,
    TopicMethod,
    TopicScore,
    centroid,
    decide,
    similarity,
)


def _topic(slug: str = "sante", **overrides: object) -> RegistryTopic:
    data: dict[str, object] = {
        "slug": slug,
        "label_fr": slug.capitalize(),
        "definition_fr": f"Tout ce qui touche à {slug}.",
        "examples": [f"Un exemple sur {slug}."],
    }
    return RegistryTopic.model_validate(data | overrides)


def test_taxonomy_version_follows_definitions_and_examples() -> None:
    taxonomy = Taxonomy((_topic("sante"), _topic("retraites")))

    # What a label is computed from: the slugs, the definitions and the examples.
    assert Taxonomy((_topic("retraites"), _topic("sante"))).version == taxonomy.version
    assert Taxonomy((_topic("sante", label_fr="Soins"), _topic("retraites"))).version == (
        taxonomy.version
    )
    changed = (
        Taxonomy((_topic("sante"),)),
        Taxonomy((_topic("sante", definition_fr="L'hôpital."), _topic("retraites"))),
        Taxonomy((_topic("sante", examples=[]), _topic("retraites"))),
        Taxonomy((_topic("soins"), _topic("retraites"))),
    )
    assert len({taxonomy.version, *(other.version for other in changed)}) == len(changed) + 1
    assert len(taxonomy.version) == 12
    assert taxonomy.slugs == ("sante", "retraites")


def test_centroid_is_the_unit_mean_of_its_vectors() -> None:
    assert centroid([[1.0, 0.0], [0.0, 1.0]]) == pytest.approx([0.5**0.5, 0.5**0.5])
    assert centroid([[3.0, 0.0]]) == pytest.approx([1.0, 0.0])
    # Vectors of any length weigh the same: each is scaled to unit length first.
    assert centroid([[10.0, 0.0], [0.0, 0.1]]) == pytest.approx([0.5**0.5, 0.5**0.5])
    for nothing in ([], [[1.0, 0.0], [-1.0, 0.0]], [[0.0, 0.0]]):
        with pytest.raises(InvariantViolationError):
            centroid(nothing)


def test_similarity_is_the_cosine_of_two_vectors() -> None:
    assert similarity([2.0, 0.0], [5.0, 0.0]) == pytest.approx(1.0)
    assert similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    assert similarity([0.0, 0.0], [1.0, 0.0]) == 0.0  # nothing is close to a zero vector


def test_a_passage_gets_every_topic_over_the_threshold() -> None:
    scores = {"sante": 0.62, "retraites": 0.50, "ecole": 0.499, "sport": -0.2}

    decision = decide(scores, threshold=0.5, margin=0.0)

    # Several themes at once, best first; a score equal to the threshold is over it.
    assert decision.assigned == (TopicScore("sante", 0.62), TopicScore("retraites", 0.50))
    assert decision.uncertain == ()
    assert decide({"sport": 0.1}, threshold=0.5, margin=0.0).assigned == ()


def test_topics_within_the_margin_are_left_to_the_arbiter() -> None:
    scores = {"sante": 0.62, "retraites": 0.52, "ecole": 0.46, "sport": 0.44, "mer": 0.55}

    decision = decide(scores, threshold=0.5, margin=0.05)

    # Certain from threshold + margin; uncertain from threshold - margin, bounds as written.
    assert decision.assigned == (TopicScore("sante", 0.62), TopicScore("mer", 0.55))
    assert decision.uncertain == (TopicScore("retraites", 0.52), TopicScore("ecole", 0.46))
    # Without an arbiter, the threshold alone decides the uncertain ones.
    assert [label.slug for label in decision.by_similarity(threshold=0.5)] == [
        "sante",
        "mer",
        "retraites",
    ]
    assert not any(label.arbitrated for label in decision.by_similarity(threshold=0.5))
    # An arbiter's answer replaces it, whatever the scores.
    settled = decision.arbitrated_by(frozenset({"ecole"}))
    assert [(label.slug, label.arbitrated) for label in settled] == [
        ("sante", False),
        ("mer", False),
        ("ecole", True),
    ]
    with pytest.raises(InvariantViolationError):
        decision.arbitrated_by(frozenset({"sport"}))  # never offered to the arbiter


def test_method_version_names_everything_that_shapes_a_label() -> None:
    arbiter = LlmSystem("mistral", "mistral-small-2603", "topics_v1@abc123")
    method = TopicMethod(
        taxonomy_version="aaaaaaaaaaaa", embedding_model="test/hashing@1", threshold=0.5, margin=0.0
    )

    others = (
        replace(method, taxonomy_version="bbbbbbbbbbbb"),
        replace(method, embedding_model="test/hashing@2"),
        replace(method, threshold=0.6),
        replace(method, margin=0.05, arbiter=arbiter),
        replace(method, margin=0.05, arbiter=replace(arbiter, prompt_version="topics_v2@def456")),
    )

    assert method.version == replace(method).version
    assert method.version.startswith("centroid-")
    assert len({method.version, *(other.version for other in others)}) == len(others) + 1
    # A margin without an arbiter decides nothing, and an arbiter needs a margin to work in.
    for wrong in ({"margin": 0.05}, {"arbiter": arbiter}, {"threshold": 1.5}, {"margin": -0.1}):
        with pytest.raises(InvariantViolationError):
            replace(method, **wrong)
