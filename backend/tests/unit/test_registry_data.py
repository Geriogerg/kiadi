# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks on the real registry files of the repository (``data/registry``)."""

from pathlib import Path

from paroles.adapters.sources.registry_files import load_persons, load_publishers
from paroles.domain.enums import TrustTier

REGISTRY_DIR = Path(__file__).resolve().parents[3] / "data" / "registry"
MVP_PERSONS = 30


def test_registry_persons_file_is_valid() -> None:
    persons = load_persons(REGISTRY_DIR / "persons.yaml")

    assert len(persons) >= MVP_PERSONS
    assert all(person.country_codes for person in persons)


def test_registry_persons_file_has_no_political_family() -> None:
    # ADR-0010: persons are not sorted into political families, not even in a comment.
    text = (REGISTRY_DIR / "persons.yaml").read_text(encoding="utf-8")

    assert "family" not in text


def test_registry_publishers_file_is_valid() -> None:
    publishers = {
        publisher.domain: publisher
        for publisher in load_publishers(REGISTRY_DIR / "publishers.yaml")
    }

    assert {"vie-publique.fr", "assemblee-nationale.fr"} <= set(publishers)
    assert publishers["vie-publique.fr"].trust_tier is TrustTier.OFFICIAL
    assert publishers["vie-publique.fr"].license == "etalab-2.0"
    assert publishers["assemblee-nationale.fr"].allowlisted_for_av is True
