# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recordings: the moment a reader is shown (roadmap S22, CLAUDE.md principle 1: a timestamp
for audio and video)."""

import pytest

from paroles.domain.enums import SourceKind
from paroles.domain.recordings import MediaSpan, recording_moment


@pytest.mark.parametrize("kind", [SourceKind.AUDIO, SourceKind.VIDEO])
def test_the_words_of_a_recording_are_shown_at_their_moment(kind: SourceKind) -> None:
    assert recording_moment(kind, 65_000, 90_000) == MediaSpan(start_ms=65_000, end_ms=90_000)


# A record of the Assemblée gives the moment of each speech in the video of its sitting: the
# source a reader is sent to is the text, so no moment is shown with it.
@pytest.mark.parametrize(
    "kind", [kind for kind in SourceKind if kind.value not in {"audio", "video"}]
)
def test_a_text_shows_no_moment_even_when_it_has_one(kind: SourceKind) -> None:
    assert recording_moment(kind, 65_000, 90_000) is None


@pytest.mark.parametrize(("start_ms", "end_ms"), [(None, None), (65_000, None), (None, 90_000)])
def test_a_recording_without_both_ends_of_its_moment_shows_none(
    start_ms: int | None, end_ms: int | None
) -> None:
    assert recording_moment(SourceKind.VIDEO, start_ms, end_ms) is None
