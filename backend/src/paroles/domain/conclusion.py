# SPDX-License-Identifier: AGPL-3.0-or-later
"""The conclusion of a search, computed by code from the labels, never by a model (ADR-0010).

Formula ``conclusion@1``, published in the methodology: among the strong passages ("pour",
``supports``, and "contre", ``contradicts``), the side with more passages and its share, a
whole percentage rounded half up ("75 % pour, 9 passages sur 12"). Nuanced and off-topic
passages are counted and shown apart; they never enter the share. Equal sides have no
majority (50 %). Under ``minimum`` strong passages there is no conclusion: one passage would
make a "100 %".

The labels are those shown (after the display floor of confidence), so the figure always
matches the columns under it. It counts the passages found in the sources covered, not the
person's opinion.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from paroles.domain.enums import StanceLabel
from paroles.domain.errors import InvariantViolationError

CONCLUSION_VERSION = "conclusion@1"


@dataclass(frozen=True, slots=True)
class LabelCounts:
    """How many passages got each label."""

    supports: int
    contradicts: int
    nuanced: int
    off_topic: int

    @classmethod
    def of(cls, labels: Iterable[StanceLabel]) -> "LabelCounts":
        counted = Counter(labels)
        return cls(
            supports=counted[StanceLabel.SUPPORTS],
            contradicts=counted[StanceLabel.CONTRADICTS],
            nuanced=counted[StanceLabel.NUANCED],
            off_topic=counted[StanceLabel.OFF_TOPIC],
        )


@dataclass(frozen=True, slots=True)
class Conclusion:
    """``majority`` is ``supports`` or ``contradicts``, None when both sides are equal."""

    majority: StanceLabel | None
    share_percent: int
    counts: LabelCounts


def conclude(labels: Iterable[StanceLabel], *, minimum: int) -> Conclusion | None:
    """The conclusion of these labels, or None under ``minimum`` strong passages.

    Raises:
        InvariantViolationError: If ``minimum`` is below 1.
    """
    if minimum < 1:
        raise InvariantViolationError(f"the minimum of strong passages is at least 1: {minimum}")
    counts = LabelCounts.of(labels)
    strong = counts.supports + counts.contradicts
    if strong < minimum:
        return None
    if counts.supports == counts.contradicts:
        return Conclusion(majority=None, share_percent=50, counts=counts)
    majority, larger = (
        (StanceLabel.SUPPORTS, counts.supports)
        if counts.supports > counts.contradicts
        else (StanceLabel.CONTRADICTS, counts.contradicts)
    )
    return Conclusion(majority=majority, share_percent=_percent(larger, strong), counts=counts)


def _percent(part: int, whole: int) -> int:
    """``100 * part / whole`` rounded half up, in integers: 62.5 gives 63, as a reader expects."""
    return (200 * part + whole) // (2 * whole)
