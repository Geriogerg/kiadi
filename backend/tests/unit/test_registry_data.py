# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks on the real registry files of the repository (``data/registry``)."""

from pathlib import Path

from paroles.adapters.sources.registry_files import load_persons, load_publishers, load_topics
from paroles.domain.enums import PublisherKind, TrustTier

REGISTRY_DIR = Path(__file__).resolve().parents[3] / "data" / "registry"
MVP_PERSONS = 29


def test_registry_persons_file_is_valid() -> None:
    persons = load_persons(REGISTRY_DIR / "persons.yaml")

    assert len(persons) >= MVP_PERSONS
    assert all(person.country_codes for person in persons)


def test_registry_publishers_file_is_valid() -> None:
    publishers = {
        publisher.domain: publisher
        for publisher in load_publishers(REGISTRY_DIR / "publishers.yaml")
    }

    assert {"vie-publique.fr", "assemblee-nationale.fr"} <= set(publishers)
    assert publishers["vie-publique.fr"].trust_tier is TrustTier.OFFICIAL
    assert publishers["vie-publique.fr"].license == "etalab-2.0"
    assert publishers["assemblee-nationale.fr"].allowlisted_for_av is True


# S21 (ADR-0034 point 14): X is the publisher of a tweet, a platform where anyone posts: its tier
# gives a tweet nothing; an account the maintainer checked makes it identified. Its other names
# are never a tweet's (twitter.com is read as x.com: the address kept is on x.com).
def test_x_is_registered_as_a_platform_without_trust() -> None:
    publishers = {
        publisher.domain: publisher
        for publisher in load_publishers(REGISTRY_DIR / "publishers.yaml")
    }

    x = publishers["x.com"]
    assert (x.name, x.kind, x.trust_tier) == (
        "X",
        PublisherKind.SOCIAL_PLATFORM,
        TrustTier.UNVERIFIED,
    )
    assert (x.allowlisted_for_av, x.license, x.hosts) == (False, None, ())


# S14: the taxonomy of the site. Its examples are sentences written for it, said by nobody.
def test_topics_registry_is_a_taxonomy_of_about_25_themes_with_invented_examples() -> None:
    topics = load_topics(REGISTRY_DIR / "topics.yaml")
    persons = load_persons(REGISTRY_DIR / "persons.yaml")

    assert 20 <= len(topics) <= 30
    for topic in topics:
        assert 3 <= len(topic.examples) <= 5, topic.slug
        assert len(set(topic.examples)) == len(topic.examples), topic.slug
        assert len(topic.definition_fr) >= 40, topic.slug
    # No name of a person of the registry in the taxonomy: nothing in it is attributed.
    surnames = {person.display_name.split()[-1].casefold() for person in persons}
    words = " ".join(
        " ".join((topic.label_fr, topic.definition_fr, *topic.examples)) for topic in topics
    ).casefold()
    assert sorted(name for name in surnames if name in words.split()) == []
