# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import date

import pytest

from paroles.domain.dates import format_partial_date, truncate
from paroles.domain.enums import DatePrecision

DAY = date(2016, 4, 6)


@pytest.mark.parametrize(
    ("precision", "expected"),
    [
        (DatePrecision.DAY, date(2016, 4, 6)),
        (DatePrecision.MONTH, date(2016, 4, 1)),
        (DatePrecision.YEAR, date(2016, 1, 1)),
    ],
)
def test_truncate_keeps_only_the_known_part(precision: DatePrecision, expected: date) -> None:
    assert truncate(DAY, precision) == expected


@pytest.mark.parametrize(
    ("precision", "expected"),
    [
        (DatePrecision.DAY, "2016-04-06"),
        (DatePrecision.MONTH, "2016-04"),
        (DatePrecision.YEAR, "2016"),
    ],
)
def test_format_shows_only_the_known_part(precision: DatePrecision, expected: str) -> None:
    assert format_partial_date(DAY, precision) == expected


def test_format_never_shows_a_first_of_january_nobody_stated() -> None:
    """Wikidata returns a date known to the year as 1 January: it must not come out as a day."""
    stored = date(1986, 1, 1)

    assert format_partial_date(stored, DatePrecision.YEAR) == "1986"
    assert "01" not in format_partial_date(stored, DatePrecision.YEAR)


def test_format_pads_early_years() -> None:
    assert format_partial_date(date(987, 3, 1), DatePrecision.MONTH) == "0987-03"
