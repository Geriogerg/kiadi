# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices of content to review (roadmap S15). Synthetic text, fictional reporters."""

from typing import Any

import pytest

from paroles.domain.enums import ReportCategory
from paroles.domain.errors import InvariantViolationError
from paroles.domain.moderation import (
    EXPLANATION_MAX_CHARS,
    EXPLANATION_MIN_CHARS,
    Notice,
    clean_notice,
)

EXPLANATION = "Cette phrase n'a pas été prononcée par la personne citée."


def notice(**changes: Any) -> Notice:
    """A notice that needs no identity, with ``changes``."""
    fields: dict[str, Any] = {
        "category": ReportCategory.NOT_A_QUOTE,
        "explanation": EXPLANATION,
        "reporter_name": None,
        "reporter_email": None,
        "good_faith": True,
    }
    return clean_notice(**(fields | changes))


# S15-A1
def test_a_notice_needs_a_substantiated_explanation() -> None:
    assert notice(explanation=f"  {EXPLANATION}\n").explanation == EXPLANATION
    shortest, longest = "x" * EXPLANATION_MIN_CHARS, "x" * EXPLANATION_MAX_CHARS
    assert (EXPLANATION_MIN_CHARS, EXPLANATION_MAX_CHARS) == (20, 5000)
    assert notice(explanation=shortest).explanation == shortest
    assert notice(explanation=f"  {longest}  ").explanation == longest

    refused = [
        "",
        "Texte trop court.",
        "x" * (EXPLANATION_MIN_CHARS - 1) + "   ",  # 20 characters only with its spaces
        "y" * (EXPLANATION_MAX_CHARS + 1),
        "Texte témoin avec un caractère\u200binvisible dedans.",
        "Texte témoin dont le sens\u202eest inversé à la lecture.",
    ]
    for explanation in refused:
        with pytest.raises(InvariantViolationError) as error:
            notice(explanation=explanation)
        # The message names the rule, never what was written.
        assert "explanation" in str(error.value)
        assert explanation.strip()[:5] not in str(error.value) or not explanation.strip()
