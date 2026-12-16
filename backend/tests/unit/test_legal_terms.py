# SPDX-License-Identifier: AGPL-3.0-or-later
"""The version of the CGU that a sign-up accepts is the one the page prints (roadmap S19)."""

import re
from datetime import date
from pathlib import Path

from paroles.domain.accounts import TERMS_VERSION

CGU = Path(__file__).resolve().parents[3] / "docs" / "legal" / "pages" / "cgu.md"
MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def test_the_terms_version_is_the_one_printed_in_the_cgu() -> None:
    printed = re.findall(r"^Version du (\d{1,2}) (\w+) (\d{4})\.$", CGU.read_text("utf-8"), re.M)

    assert len(printed) == 1
    day, month, year = printed[0]
    assert date(int(year), MONTHS.index(month) + 1, int(day)).isoformat() == TERMS_VERSION
