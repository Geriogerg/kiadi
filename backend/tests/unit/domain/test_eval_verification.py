# SPDX-License-Identifier: AGPL-3.0-or-later
"""The evaluation of quote verification (roadmap S21, ADR-0034 point 20): generated cases."""

import random

import pytest

from paroles.domain.enums import PublisherKind
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_verification import (
    CATEGORIES,
    Category,
    Layout,
    Outcome,
    PersonRef,
    Role,
    VerificationCase,
    VerificationPage,
    measure_verification,
    mutate,
    split_pages,
    with_mutations,
    word_run_in,
    words,
)

PAGE_TEXT = (
    "La présidente de région a présenté son plan. « Nous investirons 40 millions d’euros dans "
    "les écoles de la région. Nous ne céderons jamais sur la gratuité des transports. » "
    "Elle répondait aux critiques de l’opposition."
)
POSITIVE = "Nous investirons 40 millions d’euros dans les écoles de la région."
NEGATIVE = "Nous ne céderons jamais sur la gratuité des transports."
NEGATIONS = {"ne", "n", "pas", "jamais", "plus", "rien", "aucun", "aucune"}


def case(quote: str, category: Category = Category.GENUINE_SENTENCE) -> VerificationCase:
    return VerificationCase(case_id="pa-01-01", quote=quote, category=category)


def page(layout: Layout, *cases: VerificationCase) -> VerificationPage:
    return VerificationPage(
        page_id="pa-01",
        layout=layout,
        publisher_kind=PublisherKind.MEDIA,
        person=PersonRef(display_name="Maëlle Lescarbat"),
        title="Un plan pour les écoles",
        cases=cases,
        html=f"<p>{PAGE_TEXT}</p>",
    )


def by_kind(quote: str) -> dict[Category, VerificationCase]:
    return {mutation.category: mutation for mutation in mutate(case(quote), PAGE_TEXT)}


def test_every_mutation_is_named_after_its_case_and_is_never_a_run_of_the_page() -> None:
    mutations = mutate(case(POSITIVE), PAGE_TEXT)

    assert {m.category for m in mutations} == {
        Category.ALTERED_WORD,
        Category.NEGATION,
        Category.NUMBER,
        Category.DROPPED_WORD,
    }
    for mutation in mutations:
        assert mutation.case_id == f"pa-01-01~{mutation.category.value}"
        assert not word_run_in(mutation.quote, PAGE_TEXT), mutation.quote
    assert mutate(case(POSITIVE), PAGE_TEXT) == mutations  # the same every time


def test_an_altered_word_is_one_interior_word_and_never_a_typo() -> None:
    before, after = words(POSITIVE), words(by_kind(POSITIVE)[Category.ALTERED_WORD].quote)

    assert len(after) == len(before)
    changed = [i for i, (old, new) in enumerate(zip(before, after, strict=True)) if old != new]
    assert len(changed) == 1
    assert 0 < changed[0] < len(before) - 1
    old, new = before[changed[0]], after[changed[0]]
    assert sum(a != b for a, b in zip(old, new, strict=False)) + abs(len(old) - len(new)) > 2


def test_a_dropped_word_is_one_interior_word() -> None:
    before, after = words(POSITIVE), words(by_kind(POSITIVE)[Category.DROPPED_WORD].quote)

    assert len(after) == len(before) - 1
    dropped = next(i for i, word in enumerate(after) if word != before[i])
    assert 0 < dropped < len(before) - 1
    assert after == before[:dropped] + before[dropped + 1 :]


def test_a_number_changes_one_number_only_when_the_quote_has_one() -> None:
    before = words(POSITIVE)
    after = words(by_kind(POSITIVE)[Category.NUMBER].quote)
    changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]

    assert changed == [("40", "41")]
    assert Category.NUMBER not in by_kind(NEGATIVE)


def test_a_negation_is_added_to_a_positive_quote_and_removed_from_a_negative_one() -> None:
    added = words(by_kind(POSITIVE)[Category.NEGATION].quote)
    removed = words(by_kind(NEGATIVE)[Category.NEGATION].quote)

    assert NEGATIONS & set(added)
    assert not NEGATIONS & set(removed)
    assert set(removed) < set(words(NEGATIVE))


def test_a_quote_of_fewer_than_three_words_is_not_mutated() -> None:
    assert mutate(case("« inacceptable »", Category.GENUINE_FRAGMENT), PAGE_TEXT) == []


@pytest.mark.parametrize(
    ("layout", "category", "mutated"),
    [
        (Layout.PRESS_ARTICLE, Category.GENUINE_SENTENCE, True),
        (Layout.OFFICIAL_TRANSCRIPT, Category.GENUINE_TRANSCRIPT, True),
        (Layout.SHORT_PAGE, Category.GENUINE_SENTENCE, False),  # a short page is not read in full
        (Layout.PRESS_ARTICLE, Category.CLAUSE_CUT, False),  # only genuine cases in scope
        (Layout.PRESS_ARTICLE, Category.JOURNALIST_TEXT, False),
    ],
)
def test_only_genuine_cases_in_scope_of_pages_read_in_full_are_mutated(
    layout: Layout, category: Category, *, mutated: bool
) -> None:
    original = case(POSITIVE, category)

    done = with_mutations(page(layout, original), PAGE_TEXT)

    assert done.cases[0] == original
    assert (len(done.cases) > 1) is mutated


def a_page(page_id: str, layout: Layout, *categories: Category) -> VerificationPage:
    return VerificationPage(
        page_id=page_id,
        layout=layout,
        publisher_kind=PublisherKind.MEDIA,
        person=PersonRef(display_name="Maëlle Lescarbat"),
        title=page_id,
        cases=tuple(
            VerificationCase(case_id=f"{page_id}-{n:02d}", quote="un deux trois", category=c)
            for n, c in enumerate(categories, start=1)
        ),
        html="<p>un deux trois</p>",
    )


SPLIT_PAGES = [
    a_page("pa-01", Layout.PRESS_ARTICLE, Category.GENUINE_SENTENCE, Category.TYPO),
    a_page("pa-02", Layout.PRESS_ARTICLE, Category.GENUINE_SENTENCE, Category.ABSENT),
    a_page("pa-03", Layout.PRESS_ARTICLE, Category.TYPO, Category.ABSENT),
    a_page("pa-04", Layout.PRESS_ARTICLE, Category.GENUINE_SENTENCE),
    a_page("ot-01", Layout.OFFICIAL_TRANSCRIPT, Category.GENUINE_TRANSCRIPT),
    a_page("ot-02", Layout.OFFICIAL_TRANSCRIPT, Category.GENUINE_TRANSCRIPT, Category.TYPO),
]


def labels(pages: list[VerificationPage]) -> set[str]:
    return {page.layout.value for page in pages} | {
        case.category.value for page in pages for case in page.cases
    }


def test_halves_split_by_page_and_keep_every_layout_and_category() -> None:
    dev, test = split_pages(SPLIT_PAGES)

    assert sorted(p.page_id for p in dev + test) == sorted(p.page_id for p in SPLIT_PAGES)
    assert labels(dev) == labels(test) == labels(SPLIT_PAGES)
    assert split_pages(list(reversed(SPLIT_PAGES))) == (dev, test)  # whatever the order


def test_a_category_on_one_page_only_cannot_be_split() -> None:
    lonely = [*SPLIT_PAGES, a_page("pa-05", Layout.PRESS_ARTICLE, Category.COMMENTS_ONLY)]

    with pytest.raises(EvalSetError, match="comments_only"):
        split_pages(lonely)


def outcomes(category: Category, **counts: int) -> list[tuple[VerificationCase, Outcome]]:
    found: list[tuple[VerificationCase, Outcome]] = []
    for outcome, count in counts.items():
        found += [
            (
                VerificationCase(case_id="pa-01-01", quote="un deux trois", category=category),
                Outcome(outcome),
            )
            for _ in range(count)
        ]
    return found


def test_the_false_positive_rate_counts_cases_not_genuine_that_pass_with_an_upper_bound() -> None:
    report = measure_verification(
        outcomes(Category.PARAPHRASE, fail=60, review=10)
        + outcomes(Category.NEGATION, fail=29, **{"pass": 1})
        + outcomes(Category.OTHER_SPEAKER, **{"pass": 3})  # a known limit: not gated
        + outcomes(Category.SCRIPT_SHELL_ANY, error=2)
    )

    rate = report.metrics["false_positive_rate"]
    assert rate.value == pytest.approx(0.01)
    assert rate.low == pytest.approx(0.00177, abs=1e-4)
    assert rate.high == pytest.approx(0.0545, abs=1e-3)
    assert report.safety_count == 4
    assert report.false_positives == ("pa-01-01",)
    assert report.cases == 105


def test_recall_in_scope_and_overall_and_the_share_sent_to_review() -> None:
    report = measure_verification(
        outcomes(Category.GENUINE_SENTENCE, review=1, **{"pass": 9})
        + outcomes(Category.CLAUSE_CUT, review=10)
        + outcomes(Category.ABSENT, fail=20)
    )

    assert report.metrics["in_scope_recall"].value == pytest.approx(0.9)
    assert report.metrics["recall"].value == pytest.approx(9 / 20)
    assert report.metrics["review_share"].value == pytest.approx(11 / 40)
    assert report.metrics["agreement"].value == pytest.approx(39 / 40)
    assert report.metrics["false_positive_rate"].high == pytest.approx(0.1611, abs=1e-3)


def test_a_figure_without_cases_is_absent_and_every_category_has_its_row() -> None:
    report = measure_verification(outcomes(Category.ABSENT, fail=3, review=1))

    assert "in_scope_recall" not in report.metrics
    assert "recall" not in report.metrics
    (row,) = report.per_category
    assert (row.category, row.role, row.expected) == (
        Category.ABSENT,
        Role.NOT_GENUINE,
        Outcome.FAIL,
    )
    assert row.outcomes == {"fail": 3, "review": 1}


def test_words_ignore_case_punctuation_compatibility_forms_and_invisible_characters() -> None:
    assert words("« L’É\u00adtat, ﬁnalement… »") == ["l", "état", "finalement"]
    assert word_run_in("l'état finalement", "Il dit : « l’É\u200btat, ﬁnalement ».")


def planted(seed: int) -> list[VerificationPage]:
    """Twelve pages, each category written on one page of each half: a split exists."""
    rng = random.Random(seed)  # noqa: S311 (a test set, not a secret)
    ids = [f"pa-{n:02d}" for n in range(1, 13)]
    on: dict[str, list[Category]] = {page_id: [] for page_id in ids}
    for category, spec in CATEGORIES.items():
        if Layout.PRESS_ARTICLE in spec.layouts and not spec.generated:
            on[rng.choice(ids[0::2])].append(category)
            on[rng.choice(ids[1::2])].append(category)
    return [a_page(page_id, Layout.PRESS_ARTICLE, Category.ABSENT, *on[page_id]) for page_id in ids]


@pytest.mark.parametrize("seed", range(5))
def test_a_set_whose_categories_are_each_on_two_pages_is_split(seed: int) -> None:
    pages = planted(seed)

    dev, test = split_pages(pages)

    assert labels(dev) == labels(test) == labels(pages)
    assert abs(len(dev) - len(test)) <= 2


@pytest.mark.parametrize(
    ("quote", "changed"),
    [
        ("Nous ouvrirons douze classes cette année.", ("douze", "treize")),
        ("Il faudra quinze ans pour finir.", ("quinze", "seize")),
        ("Elle a promis soixante logements neufs.", ("soixante", "soixante-dix")),
    ],
)
def test_a_number_written_in_words_is_changed(quote: str, changed: tuple[str, str]) -> None:
    (mutation,) = [m for m in mutate(case(quote), "") if m.category is Category.NUMBER]

    assert mutation.quote == quote.replace(*changed)


def test_an_added_negation_surrounds_the_word_after_a_subject_pronoun() -> None:
    quote = "Demain nous financerons les pistes cyclables."

    (mutation,) = [m for m in mutate(case(quote), "") if m.category is Category.NEGATION]

    assert mutation.quote == "Demain nous ne financerons pas les pistes cyclables."


def test_the_false_positive_rate_of_the_written_cases_is_reported_apart() -> None:
    # Generated cases are never a run of their page: they cannot pass a check that asks for one,
    # and would lower the rate of a set mostly generated. The written ones are reported alone.
    report = measure_verification(
        outcomes(Category.PARAPHRASE, fail=9, **{"pass": 1})
        + outcomes(Category.ALTERED_WORD, fail=90)
    )

    assert report.metrics["false_positive_rate"].value == pytest.approx(0.01)
    written = report.metrics["false_positive_rate_written"]
    assert written.value == pytest.approx(0.1)
    assert written.high == pytest.approx(0.4042, abs=1e-3)
