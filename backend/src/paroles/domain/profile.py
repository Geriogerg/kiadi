# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person (roadmap S14): what they talked about, and when.

A profile shows what the default search shows: public statements, not unverifiable, of an
active person. Its timeline lists statements, newest first, the undated ones last. Each one
is shown by an excerpt, always an exact slice of its words that says whether words lie before
or after it. Its card lists the person's accounts on X (S21), those Wikidata alone gives marked.
"""

import base64
import binascii
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Self
from uuid import UUID

from paroles.domain.dates import format_partial_date
from paroles.domain.entities import Person, Source, Statement
from paroles.domain.enums import DatePrecision, SourceKind
from paroles.domain.errors import InvalidCursorError
from paroles.domain.ids import StatementId

# The most characters of an excerpt: about three lines of the timeline.
EXCERPT_CHARS = 280
# A cursor is short: anything longer was not given by this server.
_CURSOR_MAX_CHARS = 200
_WHITESPACE = re.compile(r"\s")


@dataclass(frozen=True, slots=True)
class Excerpt:
    """An exact slice of a statement's words; ``cut_*`` say that words lie around it."""

    text: str
    cut_before: bool = False
    cut_after: bool = False


def excerpt_of(
    text: str, *, start: int = 0, end: int | None = None, limit: int = EXCERPT_CHARS
) -> Excerpt:
    """``text[start:end]``, cut between two words if it is over ``limit`` characters."""
    end = len(text) if end is None else end
    words = text[start:end].strip()
    cut_after = bool(text[end:].strip())
    if len(words) > limit:
        head = words[: limit + 1]
        # The last whitespace within the limit; a single endless word is cut where it must.
        space = max((found.start() for found in _WHITESPACE.finditer(head)), default=0)
        words = (head[:space] if space > 0 else head[:limit]).rstrip()
        cut_after = True
    return Excerpt(text=words, cut_before=bool(text[:start].strip()), cut_after=cut_after)


@dataclass(frozen=True, slots=True)
class SpokenDate:
    """When something was said, with what is known of it (the year, the month or the day)."""

    at: datetime
    precision: DatePrecision

    def display(self) -> str:
        """``2016``, ``2016-04`` or ``2016-04-01``: never a part nobody stated."""
        return format_partial_date(self.at.astimezone(UTC).date(), self.precision)


@dataclass(frozen=True, slots=True)
class XAccount:
    """An account of the person on X: ``checked`` by the maintainer (a tweet of it is the
    person's), or given by Wikidata only (shown, never trusted; ADR-0034 point 15)."""

    handle: str
    checked: bool


def x_accounts_of(person: Person) -> tuple[XAccount, ...]:
    """The person's accounts on X as a profile shows them: the checked ones, then those only
    Wikidata gives; a handle once (X compares them casefolded), checked if it was."""
    shown = [XAccount(handle, checked=True) for handle in person.x_accounts]
    seen = {handle.casefold() for handle in person.x_accounts}
    for handle in person.x_accounts_wikidata:
        if handle.casefold() not in seen:
            seen.add(handle.casefold())
            shown.append(XAccount(handle, checked=False))
    return tuple(shown)


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much of a person the corpus holds: what their profile and a search rest on."""

    statements: int
    passages: int
    first: SpokenDate | None = None
    last: SpokenDate | None = None


@dataclass(frozen=True, slots=True)
class CoveredPerson:
    """An active person with at least one statement that a default search finds (S36)."""

    person: Person
    statements: int


@dataclass(frozen=True, slots=True)
class TopicRef:
    slug: str
    label: str


@dataclass(frozen=True, slots=True)
class TopicCount:
    """A theme and how many passages of the person carry it."""

    slug: str
    label: str
    definition: str | None
    passages: int


def _folded(label: str) -> str:
    """The label without accents nor case: "École" sorts with the other E's."""
    decomposed = unicodedata.normalize("NFKD", label)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def most_present_first(counts: Sequence[TopicCount]) -> list[TopicCount]:
    """The themes with the most passages first; the same count, by label."""
    return sorted(counts, key=lambda item: (-item.passages, _folded(item.label), item.slug))


def by_label(topics: Sequence[TopicRef]) -> list[TopicRef]:
    return sorted(topics, key=lambda item: (_folded(item.label), item.slug))


@dataclass(frozen=True, slots=True, kw_only=True)
class TimelineFilters:
    """What narrows a timeline. ``since`` and ``until`` are whole days (UTC), both included;
    with either, an undated statement is left out. A date known to the year or the month
    counts as the first day of its period."""

    topic: str | None = None
    since: date | None = None
    until: date | None = None
    source_kind: SourceKind | None = None


@dataclass(frozen=True, slots=True)
class TimelineCursor:
    """Where a page of the timeline ended: the next one starts just after this statement."""

    spoken_at: datetime | None
    statement_id: StatementId

    def encode(self) -> str:
        """An opaque token, safe in a URL."""
        payload = {
            "t": None if self.spoken_at is None else self.spoken_at.isoformat(),
            "i": str(self.statement_id),
        }
        raw = json.dumps(payload, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, value: str) -> Self:
        """The cursor that ``encode`` wrote.

        Raises:
            InvalidCursorError: For anything else. The message never holds the value.
        """
        if not value or len(value) > _CURSOR_MAX_CHARS:
            raise InvalidCursorError("the cursor is not one of this server")
        try:
            raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
            payload = json.loads(raw)
            moment, statement = payload["t"], payload["i"]
            spoken_at = None if moment is None else datetime.fromisoformat(moment)
            statement_id = StatementId(UUID(statement))
        except (binascii.Error, ValueError, KeyError, TypeError, AttributeError):
            raise InvalidCursorError("the cursor is not one of this server") from None
        if spoken_at is not None and spoken_at.tzinfo is None:
            raise InvalidCursorError("the cursor is not one of this server")
        return cls(spoken_at, statement_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class TimelineEntry:
    """One statement of the timeline, with what a reader needs to place it."""

    statement: Statement
    source: Source
    excerpt: Excerpt
    publisher: str | None = None
    contributor: str | None = None  # the handle of who brought it
    contributor_profile: bool = False  # whether the site shows their contributor page
    topics: Sequence[TopicRef] = ()

    def cursor(self) -> TimelineCursor:
        return TimelineCursor(self.statement.spoken_at, self.statement.id)


@dataclass(frozen=True, slots=True, kw_only=True)
class ContributedStatement:
    """A statement a contributor brought, as their public profile lists it (S24): with the
    person who said it."""

    statement: Statement
    source: Source
    excerpt: Excerpt
    person_name: str
    publisher: str | None = None

    def cursor(self) -> TimelineCursor:
        return TimelineCursor(self.statement.spoken_at, self.statement.id)


@dataclass(frozen=True, slots=True)
class ContributorCounts:
    """What a contributor brought (S24): the statements a default list shows, and those that
    moderation hid or removed. Nothing that waits, was refused or withdrawn."""

    published: int
    moderated: int
