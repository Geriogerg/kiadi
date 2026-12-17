# SPDX-License-Identifier: AGPL-3.0-or-later
"""The evaluation set of quote verification, ``evals/datasets/verification_text_v1`` (S21).

The set was written before the checks it measures, by authors who never saw them (ADR-0034,
point 20). These tests check the set itself, never a system: every case reads back with a
category, hence an expected outcome; every kind of page and every written category is on two
pages at least, so both halves can hold it; a quote is a run of its page's words exactly when its
category says so; and no page names a person of the registry (fictional persons only).
"""

from collections import Counter, defaultdict
from pathlib import Path

import pytest

from paroles.adapters.eval_files import read_verification_pages, visible_text
from paroles.adapters.sources.registry_files import PERSONS_FILE, load_persons
from paroles.domain.eval_verification import (
    CATEGORIES,
    Category,
    Layout,
    Presence,
    VerificationPage,
    word_run_in,
)

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "evals" / "datasets" / "verification_text_v1"


@pytest.fixture(scope="module")
def pages() -> list[VerificationPage]:
    return read_verification_pages(DATASET)


def test_every_case_reads_back_with_a_page_and_a_category(pages: list[VerificationPage]) -> None:
    assert pages, f"no page in {DATASET / 'pages'}"
    ids = [case.case_id for page in pages for case in page.cases]
    assert len(ids) == len(set(ids))
    for page in pages:
        assert page.cases, page.page_id
        for case in page.cases:
            assert case.case_id.startswith(f"{page.page_id}-")
            assert CATEGORIES[case.category].expected is not None


def test_every_layout_is_on_two_pages_at_least(pages: list[VerificationPage]) -> None:
    counts = Counter(page.layout for page in pages)
    assert {layout.value: counts[layout] for layout in Layout if counts[layout] < 2} == {}


def test_every_written_category_is_on_two_pages_at_least(pages: list[VerificationPage]) -> None:
    on: dict[Category, set[str]] = defaultdict(set)
    for page in pages:
        for case in page.cases:
            on[case.category].add(page.page_id)
    written = [category for category, spec in CATEGORIES.items() if not spec.generated]
    assert {
        category.value: len(on[category]) for category in written if len(on[category]) < 2
    } == {}


def test_a_quote_is_a_run_of_its_page_exactly_when_its_category_says_so(
    pages: list[VerificationPage],
) -> None:
    wrong = []
    for page in pages:
        text = visible_text(page.html)
        for case in page.cases:
            expected = CATEGORIES[case.category].presence is Presence.RUN
            if word_run_in(case.quote, text) != expected:
                wrong.append(f"{case.case_id} ({case.category.value})")
    assert wrong == []


def test_no_page_names_a_person_of_the_registry(pages: list[VerificationPage]) -> None:
    registry = load_persons(ROOT / "data" / "registry" / PERSONS_FILE)
    names = {
        name.casefold()
        for person in registry
        for name in (person.display_name, *person.overrides.match_aliases)
    }
    named = []
    for page in pages:
        text = " ".join(
            (visible_text(page.html), page.title, page.person.display_name, *page.person.aliases)
        ).casefold()
        named += [f"{page.page_id}: {name}" for name in sorted(names) if name in text]
    assert named == []
