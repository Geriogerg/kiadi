# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader's feedback on a stance label: "Ce classement me semble faux" (roadmap S12).

The reader suggests another label and may add a comment. The comment is free text: it is kept
12 months, never shown and never logged (docs/legal/retention.md).
"""

from paroles.domain.errors import InvariantViolationError
from paroles.domain.hypothesis import has_hidden_characters

# The longest comment, in characters once trimmed.
COMMENT_MAX_CHARS = 500


def clean_comment(comment: str | None) -> str | None:
    """The comment as stored: trimmed, ``None`` when nothing is left.

    Raises:
        InvariantViolationError: If it is longer than ``COMMENT_MAX_CHARS`` or holds a character
            nobody sees. The message never holds the comment.
    """
    if comment is None:
        return None
    if has_hidden_characters(comment):
        raise InvariantViolationError("The comment holds invisible or unassigned characters.")
    trimmed = comment.strip()
    if len(trimmed) > COMMENT_MAX_CHARS:
        raise InvariantViolationError(
            f"The comment must hold at most {COMMENT_MAX_CHARS} characters."
        )
    return trimmed or None
