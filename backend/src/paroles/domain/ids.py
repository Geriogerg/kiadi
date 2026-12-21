# SPDX-License-Identifier: AGPL-3.0-or-later
"""Typed identifiers and a UUID version 7 generator.

Python 3.13 has no ``uuid.uuid7()``. The database default is PostgreSQL 18's ``uuidv7()``;
this generator serves identifiers that must exist before the insert.
"""

import secrets
import time
from typing import NewType
from uuid import UUID

PersonId = NewType("PersonId", UUID)
PublisherId = NewType("PublisherId", UUID)
SourceId = NewType("SourceId", UUID)
StatementId = NewType("StatementId", UUID)
PassageId = NewType("PassageId", UUID)
ContributionId = NewType("ContributionId", UUID)
VerificationCheckId = NewType("VerificationCheckId", UUID)
UserId = NewType("UserId", UUID)
TranscriptId = NewType("TranscriptId", UUID)
SpeakerAttributionId = NewType("SpeakerAttributionId", UUID)
TopicId = NewType("TopicId", UUID)
ClaimQueryId = NewType("ClaimQueryId", UUID)
ReportId = NewType("ReportId", UUID)
ModerationActionId = NewType("ModerationActionId", UUID)
ReplyId = NewType("ReplyId", UUID)
LoginLinkId = NewType("LoginLinkId", UUID)
SessionId = NewType("SessionId", UUID)
AppealId = NewType("AppealId", UUID)

_MAX_TIMESTAMP_MS = (1 << 48) - 1
_VERSION_7 = 0x7
_RFC_VARIANT = 0b10


def uuid7(timestamp_ms: int | None = None) -> UUID:
    """Return a time-ordered UUID (RFC 9562, version 7).

    Layout: 48-bit Unix timestamp in milliseconds, 4-bit version, 12 random bits, 2-bit variant,
    62 random bits. Identifiers created in different milliseconds sort chronologically.

    Args:
        timestamp_ms: Unix time in milliseconds; defaults to the current time.

    Raises:
        ValueError: If ``timestamp_ms`` does not fit in 48 bits.
    """
    if timestamp_ms is None:
        timestamp_ms = time.time_ns() // 1_000_000
    if not 0 <= timestamp_ms <= _MAX_TIMESTAMP_MS:
        raise ValueError(f"timestamp_ms out of range: {timestamp_ms}")
    rand_a = secrets.randbits(12)
    rand_b = secrets.randbits(62)
    value = (
        (timestamp_ms << 80) | (_VERSION_7 << 76) | (rand_a << 64) | (_RFC_VARIANT << 62) | rand_b
    )
    return UUID(int=value)
