# SPDX-License-Identifier: AGPL-3.0-or-later
"""The moment of words in a recording, as the API gives it (roadmap S22, CLAUDE.md principle 1:
a timestamp for audio and video)."""

from pydantic import BaseModel

from paroles.domain.enums import SourceKind
from paroles.domain.recordings import recording_moment


class MediaSpanOut(BaseModel):
    start_ms: int
    end_ms: int


def moment_out(kind: SourceKind, start_ms: int | None, end_ms: int | None) -> MediaSpanOut | None:
    """The moment a reader is shown with words of a source of ``kind``: an audio's or a
    video's only (``domain.recordings.recording_moment``)."""
    span = recording_moment(kind, start_ms, end_ms)
    return None if span is None else MediaSpanOut(start_ms=span.start_ms, end_ms=span.end_ms)
