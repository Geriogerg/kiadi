# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks on the real registry files of the repository (``data/registry``)."""

from pathlib import Path

import pytest

from paroles.adapters.sources.registry_files import load_persons, load_publishers
from paroles.domain.enums import TrustTier
from paroles.domain.registry import balance_shortfalls
from paroles.settings import Settings

REGISTRY_DIR = Path(__file__).resolve().parents[3] / "data" / "registry"
UNUSED_DB_URL = "postgresql+psycopg://user:unused@127.0.0.1:1/unused"


MIN_PERSONS_PER_FAMILY = 4  # the published balance grid (docs/01-hypotheses.md)
MVP_PERSONS = 30


def test_balance_grid() -> None:
    # The published minimum, not the setting: a local override must not weaken this check.
    persons = load_persons(REGISTRY_DIR / "persons.yaml")

    assert balance_shortfalls(persons, MIN_PERSONS_PER_FAMILY) == ()


def test_default_minimum_is_the_published_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PAROLES_REGISTRY_MIN_PERSONS_PER_FAMILY", raising=False)
    settings = Settings(_env_file=None, database_url=UNUSED_DB_URL)

    assert settings.registry_min_persons_per_family == MIN_PERSONS_PER_FAMILY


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
