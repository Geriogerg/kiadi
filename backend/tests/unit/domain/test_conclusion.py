# SPDX-License-Identifier: AGPL-3.0-or-later
"""The figure under a search's columns, computed by code from the labels (roadmap S11, ADR-0010).

Every expected value is computed by hand in the test's comment.
"""

import pytest

from paroles.domain.conclusion import Conclusion, LabelCounts, conclude
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import InvariantViolationError

FOR, AGAINST = StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS
NUANCED, OFF = StanceLabel.NUANCED, StanceLabel.OFF_TOPIC


def labels(supports: int = 0, contradicts: int = 0, nuanced: int = 0, off: int = 0) -> list:
    return [FOR] * supports + [AGAINST] * contradicts + [NUANCED] * nuanced + [OFF] * off


# S11-T01
def test_the_majority_side_and_its_share_of_the_strong_passages() -> None:
    # 9 pour and 3 contre: 9 / (9 + 3) = 75 %; the nuanced and off-topic ones are only counted.
    conclusion = conclude(labels(9, 3, 3, 2), minimum=3)

    assert conclusion == Conclusion(
        majority=FOR,
        share_percent=75,
        counts=LabelCounts(supports=9, contradicts=3, nuanced=3, off_topic=2),
    )


# S11-T02
def test_a_majority_against_is_rounded_half_up() -> None:
    # 1 pour, 2 contre: 2 / 3 = 66.67 % -> 67 % contre.
    against = conclude(labels(1, 2), minimum=3)
    # 5 pour, 3 contre: 5 / 8 = 62.5 % -> 63 % (half up; round() would give 62).
    half = conclude(labels(5, 3), minimum=3)
    # 1 pour, 7 contre: 7 / 8 = 87.5 % -> 88 % contre.
    other_half = conclude(labels(1, 7), minimum=3)

    assert against is not None
    assert (against.majority, against.share_percent) == (AGAINST, 67)
    assert half is not None
    assert (half.majority, half.share_percent) == (FOR, 63)
    assert other_half is not None
    assert (other_half.majority, other_half.share_percent) == (AGAINST, 88)


# S11-T03
def test_a_tie_has_no_majority_side() -> None:
    # 2 pour, 2 contre: neither side has the majority; each has 2 / 4 = 50 %.
    conclusion = conclude(labels(2, 2, 1), minimum=3)

    assert conclusion == Conclusion(
        majority=None,
        share_percent=50,
        counts=LabelCounts(supports=2, contradicts=2, nuanced=1, off_topic=0),
    )


# S11-T04
def test_no_passage_gives_no_conclusion() -> None:
    assert conclude([], minimum=1) is None


# S11-T05
def test_under_the_minimum_of_strong_passages_no_conclusion() -> None:
    # 1 pour and 1 contre are 2 strong passages, under 3; the 5 nuanced ones do not count.
    assert conclude(labels(1, 1, 5), minimum=3) is None
    # 2 pour and 1 contre: exactly 3 strong passages, 2 / 3 = 66.67 % -> 67 % pour.
    at_minimum = conclude(labels(2, 1), minimum=3)
    assert at_minimum is not None
    assert (at_minimum.majority, at_minimum.share_percent) == (FOR, 67)


# S11-T06
@pytest.mark.parametrize("minimum", [0, -1])
def test_the_minimum_is_at_least_one(minimum: int) -> None:
    with pytest.raises(InvariantViolationError, match="at least 1"):
        conclude(labels(2, 1), minimum=minimum)
