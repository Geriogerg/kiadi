# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader's comment on a stance label (roadmap S12). Synthetic text."""

import pytest

from paroles.domain.errors import InvariantViolationError
from paroles.domain.feedback import COMMENT_MAX_CHARS, clean_comment


@pytest.mark.parametrize(
    ("comment", "stored"),
    [
        (None, None),
        ("", None),
        (" \n\t ", None),
        ("  Ce passage parle d'autre chose.\n", "Ce passage parle d'autre chose."),
        ("Deux\nlignes.", "Deux\nlignes."),
        ("x" * COMMENT_MAX_CHARS, "x" * COMMENT_MAX_CHARS),
        (" " * 300 + "x" * COMMENT_MAX_CHARS + " " * 300, "x" * COMMENT_MAX_CHARS),
    ],
)
def test_a_comment_is_stored_trimmed_or_not_at_all(comment: str | None, stored: str | None) -> None:
    assert clean_comment(comment) == stored


@pytest.mark.parametrize(
    "comment",
    ["x" * (COMMENT_MAX_CHARS + 1), "zéro\u200blargeur", "nul\x00", "sens\u202einversé"],
)
def test_a_refused_comment_is_not_quoted_in_the_error(comment: str) -> None:
    with pytest.raises(InvariantViolationError) as refused:
        clean_comment(comment)

    assert comment[:4] not in str(refused.value)
