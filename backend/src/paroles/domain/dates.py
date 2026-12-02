# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dates known only to the year or the month.

Such a date is stored as the first day of its period, next to its precision. Every display goes
through `format_partial_date`, so that a day or a month nobody stated is never shown.
"""

from datetime import date

from paroles.domain.enums import DatePrecision


def truncate(day: date, precision: DatePrecision) -> date:
    """Return the first day of the period that ``precision`` says is known."""
    if precision is DatePrecision.YEAR:
        return day.replace(month=1, day=1)
    if precision is DatePrecision.MONTH:
        return day.replace(day=1)
    return day


def format_partial_date(day: date, precision: DatePrecision) -> str:
    """Return the date in ISO 8601 with only the known parts: ``2016``, ``2016-04``, ``2016-04-01``.

    This is the form the API returns; a client that writes the date in words does it from this
    string, never from the stored day.
    """
    if precision is DatePrecision.YEAR:
        return f"{day.year:04d}"
    if precision is DatePrecision.MONTH:
        return f"{day.year:04d}-{day.month:02d}"
    return day.isoformat()
