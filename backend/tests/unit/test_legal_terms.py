# SPDX-License-Identifier: AGPL-3.0-or-later
"""The version of the CGU that a sign-up accepts is the one the page prints (roadmap S19), and
the window to contest a decision the pages give is the code's (S25c)."""

import re
from datetime import date
from pathlib import Path

import pytest

from paroles.domain.accounts import TERMS_VERSION
from paroles.domain.moderation import APPEAL_WINDOW_MONTHS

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


CONTACT = CGU.parent / "contact-dsa.md"
# The appeal window in words, as the pages write it.
IN_WORDS = {3: "trois", 6: "six", 12: "douze"}


def section(document: Path, anchor: str) -> str:
    """The text of the section ``{#anchor}`` of a page, up to the next one."""
    text = document.read_text("utf-8")
    heading = f"{{#{anchor}}}"
    assert heading in text, f"{document.name} has no section #{anchor}"
    start = text.index(heading)
    end = text.find("\n## ", start)
    return text[start : None if end == -1 else end]


# S25c-c60: the window to contest a decision is written in two sections only (cgu #recours and
# contact-dsa #contester, docs/legal/retention.md keeps the retention periods in confidentialite
# #durees), and it is the code's: an appeal is taken until the last day of the
# ``APPEAL_WINDOW_MONTHS`` months after the decision (domain/appeal.py).
@pytest.mark.parametrize(("document", "anchor"), [(CGU, "recours"), (CONTACT, "contester")])
def test_the_appeal_window_in_the_pages_is_the_codes(document: Path, anchor: str) -> None:
    said = section(document, anchor)

    assert set(re.findall(r"\b(\w+) mois\b", said)) == {IN_WORDS[APPEAL_WINDOW_MONTHS]}
    assert not re.search(r"\b(jours?|semaines?|ans|années?|heures?)\b", said)
