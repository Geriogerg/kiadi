# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices of content to review (roadmap S15, docs/08-legal-checklist.md).

A reader names a statement or a passage, a category and an explanation. What a reader writes
(explanation, name, e-mail address) is personal data: an error names the rule that refused it,
never the value.
"""

from dataclasses import dataclass

from paroles.domain.enums import ReportCategory
from paroles.domain.errors import InvariantViolationError
from paroles.domain.hypothesis import has_hidden_characters

# The explanation of a notice, in characters once trimmed: enough to say what is wrong.
EXPLANATION_MIN_CHARS = 20
EXPLANATION_MAX_CHARS = 5000


@dataclass(frozen=True, slots=True)
class Notice:
    """A notice as stored: cleaned, with the identity its category needs."""

    category: ReportCategory
    explanation: str
    reporter_name: str | None
    reporter_email: str | None


def clean_notice(
    *,
    category: ReportCategory,
    explanation: str,
    reporter_name: str | None,
    reporter_email: str | None,
    good_faith: bool,
) -> Notice:
    """The notice as stored.

    Raises:
        InvariantViolationError: If a rule is broken. The message never holds what was sent.
    """
    return Notice(
        category=category,
        explanation=_explanation(explanation),
        reporter_name=reporter_name,
        reporter_email=reporter_email,
    )


def _explanation(explanation: str) -> str:
    if has_hidden_characters(explanation):
        raise InvariantViolationError("The explanation holds invisible or unassigned characters.")
    trimmed = explanation.strip()
    if not EXPLANATION_MIN_CHARS <= len(trimmed) <= EXPLANATION_MAX_CHARS:
        raise InvariantViolationError(
            f"The explanation must hold between {EXPLANATION_MIN_CHARS} and "
            f"{EXPLANATION_MAX_CHARS} characters."
        )
    return trimmed
