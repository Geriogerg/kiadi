# SPDX-License-Identifier: AGPL-3.0-or-later
"""A batch: the entries a person with the importer role uploads in one file (roadmap S37,
ADR-0037). Pure functions, no I/O.

A batch is one contribution: what it keeps is the entries of the file, validated, each with its
line, and the licence its importer declared; never the file itself. Its lines pass the rules of
the format and the rules a single proposal passes (S20): a page of a public site, never X, never
an audio nor a video (they go through the contribution form, where a tweet is read and a
recording waits for a person), a short quotation when the words keep their rights, and neither
the title nor the publication day of its source (no check reads them). Only a sample
of its lines is read against its sources; a moderator then accepts or refuses the whole batch.
"""

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Self
from urllib.parse import urlsplit

from pydantic import ValidationError

from paroles.domain.contribution import CheckOutcome
from paroles.domain.contribution_entry import public_page
from paroles.domain.entry_format import (
    EntryError,
    EntryErrorCode,
    EntryV1,
    Licence,
    stored_entry,
)
from paroles.domain.enums import CheckKind, CheckResult, SourceKind
from paroles.domain.errors import InvariantViolationError, ProposalRefusal, ProposalRefusedError
from paroles.domain.ids import ContributionId
from paroles.domain.verification_queue import quote_fingerprint
from paroles.domain.x_addresses import is_x_copy, is_x_host

BATCH_FORMAT = "paroles.import_batch/1"
# The kinds of source a batch holds: texts whose page a check can read. A tweet and a recording
# go through the contribution form (S21, S22).
BATCH_KINDS = frozenset(
    {SourceKind.SPEECH_TEXT, SourceKind.PARLIAMENT_RECORD, SourceKind.PRESS_ARTICLE}
)
# The hosts of recordings and social networks best known as of December 2026, with their other
# names and short links, and their subdomains: a line there is refused whatever kind it declares
# (a page of one of them holds a recording or a post, whose words need their moment or their
# author). Another one is read as any site, its sample read like any page (a site that mixes
# articles and recordings, such as a broadcaster's, among them); X has its own rule
# (``x_addresses``).
MEDIA_AND_SOCIAL_HOSTS = frozenset(
    {
        # Videos.
        "youtube.com",
        "youtu.be",
        "youtube-nocookie.com",
        "youtube.fr",
        "youtube.be",
        "youtube.ch",
        "youtube.ca",
        "youtube.de",
        "youtube.es",
        "youtube.it",
        "youtube.co.uk",
        "videos.assemblee-nationale.fr",
        "videos.senat.fr",
        "france.tv",
        "dailymotion.com",
        "dai.ly",
        "vimeo.com",
        "twitch.tv",
        "rumble.com",
        "tiktok.com",
        # Sounds.
        "soundcloud.com",
        "spotify.com",
        "deezer.com",
        "podcasts.apple.com",
        "music.apple.com",
        "spoti.fi",
        "ausha.co",
        "acast.com",
        # Social networks.
        "facebook.com",
        "fb.com",
        "fb.me",
        "fb.watch",
        "instagram.com",
        "instagr.am",
        "threads.net",
        "threads.com",
        "linkedin.com",
        "lnkd.in",
        "bsky.app",
        "reddit.com",
        "redd.it",
        "t.me",
        "telegram.me",
        "snapchat.com",
        "mastodon.social",
    }
)
C = EntryErrorCode


def _is_media_or_social(url: str) -> bool:
    host = (urlsplit(url).hostname or "").rstrip(".")
    labels = host.split(".")
    return any(".".join(labels[at:]) in MEDIA_AND_SOCIAL_HOSTS for at in range(len(labels)))


# --- What a batch keeps --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchLine:
    """One entry of the file, with the line it was written on."""

    line: int
    entry: EntryV1


@dataclass(frozen=True, slots=True)
class BatchPayload:
    """What the contribution of a batch keeps: the licence its importer declared, the entries
    of the file to decide, and the lines left out because their words are already public."""

    licence: Licence
    lines: tuple[BatchLine, ...]
    skipped: tuple[int, ...] = ()

    def payload(self) -> dict[str, object]:
        return {
            "format": BATCH_FORMAT,
            "licence": self.licence.value,
            "entries": [
                {"line": line.line, "entry": line.entry.to_json_dict()} for line in self.lines
            ],
            "skipped": list(self.skipped),
        }

    @classmethod
    def read(cls, payload: Mapping[str, object]) -> Self:
        """The batch a contribution keeps.

        Raises:
            InvariantViolationError: If ``payload`` is not a batch of this format.
        """
        if payload.get("format") != BATCH_FORMAT:
            raise InvariantViolationError(f"not a batch of the format {BATCH_FORMAT}")
        entries, skipped = payload.get("entries"), payload.get("skipped")
        if not isinstance(entries, list) or not isinstance(skipped, list):
            raise InvariantViolationError("a batch holds its entries and its skipped lines")
        try:
            return cls(
                licence=Licence(str(payload["licence"])),
                lines=tuple(
                    BatchLine(int(item["line"]), stored_entry(item["entry"])) for item in entries
                ),
                skipped=tuple(int(line) for line in skipped),
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            raise InvariantViolationError(
                "a batch holds its licence, and each entry with its line"
            ) from None


@dataclass(frozen=True, slots=True)
class BatchHeader:
    """What a batch tells of itself to its importer's pages, its entries not read again: the
    licence, how many entries it holds, and the lines left out as already public."""

    licence: Licence
    entries: int
    skipped: tuple[int, ...] = ()

    @classmethod
    def read(cls, payload: Mapping[str, object]) -> Self:
        """The header of the batch a contribution keeps.

        Raises:
            InvariantViolationError: If ``payload`` is not a batch of this format.
        """
        if payload.get("format") != BATCH_FORMAT:
            raise InvariantViolationError(f"not a batch of the format {BATCH_FORMAT}")
        entries, skipped = payload.get("entries"), payload.get("skipped")
        if not isinstance(entries, list) or not isinstance(skipped, list):
            raise InvariantViolationError("a batch holds its entries and its skipped lines")
        try:
            return cls(
                Licence(str(payload["licence"])),
                entries=len(entries),
                skipped=tuple(int(line) for line in skipped),
            )
        except (KeyError, TypeError, ValueError):
            raise InvariantViolationError("a batch holds its licence") from None


# --- The sample ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchSample:
    """The lines of a batch the worker checks against their sources, drawn once with ``seed``
    at its first claim (``sample_lines``). Never part of the batch, never shown to whoever
    sent it: knowing it would let them send good lines there only."""

    batch_id: ContributionId
    seed: str
    lines: tuple[int, ...]
    drawn_at: datetime

    def __post_init__(self) -> None:
        if not self.seed:
            raise InvariantViolationError("a sample is drawn with a seed")
        if list(self.lines) != sorted(set(self.lines)) or any(line < 1 for line in self.lines):
            raise InvariantViolationError("a sample names lines of its file, once each, in order")
        if self.drawn_at.tzinfo is None:
            raise InvariantViolationError("drawn_at must be timezone-aware")


def sample_lines(seed: str, lines: Iterable[int], size: int) -> tuple[int, ...]:
    """The lines of a sample of ``size`` drawn with ``seed``, in order: those whose SHA-256 of
    ``seed:line`` is the smallest. The same seed draws the same lines everywhere, always."""

    def rank(line: int) -> str:
        return hashlib.sha256(f"{seed}:{line}".encode()).hexdigest()

    return tuple(sorted(sorted(set(lines), key=rank)[:size]))


def sample_step(line: int) -> str:
    """The step of the worker that checks a sampled line (``pipeline_step.step``)."""
    return f"sample:{line}"


class SampleVerdict(StrEnum):
    """What the checks found on a sampled line: its words as they are on the page, words the
    page contradicts, words a person would have to look at, or a page that could not be read."""

    FOUND = "found"
    CONTRADICTED = "contradicted"
    HELD = "held"
    UNREAD = "unread"


_CONTRADICTING = frozenset({CheckKind.TEXT_MATCH, CheckKind.SPEAKER_IDENTITY})


def sample_verdict(outcomes: Iterable[CheckOutcome]) -> SampleVerdict:
    """What the checks of a sampled line found (the publisher and the copy do not count: a
    batch is never trusted for its publisher, and keeps no copy)."""
    results = {outcome.kind: outcome.result for outcome in outcomes}
    if any(results.get(kind) is CheckResult.FAIL for kind in _CONTRADICTING):
        return SampleVerdict.CONTRADICTED
    text = results.get(CheckKind.TEXT_MATCH)
    reached = results.get(CheckKind.URL_REACHABLE, CheckResult.PASS)
    if text is None or text is CheckResult.ERROR or reached is not CheckResult.PASS:
        return SampleVerdict.UNREAD
    speaker = results.get(CheckKind.SPEAKER_IDENTITY, CheckResult.PASS)
    if text is CheckResult.PASS and speaker is CheckResult.PASS:
        return SampleVerdict.FOUND
    return SampleVerdict.HELD


# --- The rules of a line -------------------------------------------------------------------------

_URL = "source.url"
_ADDRESS_CODES = {
    ProposalRefusal.NOT_A_PAGE: C.NOT_A_PAGE,
    ProposalRefusal.NOT_PUBLIC: C.NOT_PUBLIC,
    ProposalRefusal.CREDENTIALS: C.CREDENTIALS,
}


def _is_x(url: str) -> bool:
    host = urlsplit(url).hostname
    return is_x_copy(url) or (host is not None and is_x_host(host))


def _fields_not_in_batch(line: int, entry: EntryV1) -> list[EntryError]:
    """The fields a reader would see that the sample never checks: the title and the
    publication day of the source (the sample reads the words only), and a moment of a
    recording (a batch holds texts)."""
    locator = entry.locator
    given = {
        "source.title": entry.source.title is not None,
        "source.published_at": entry.source.published_at is not None,
        "locator.start_ms": locator is not None and locator.start_ms is not None,
        "locator.end_ms": locator is not None and locator.end_ms is not None,
    }
    return [
        EntryError(
            line,
            field,
            "a batch holds texts, and gives neither the title nor the publication day of a source",
            C.FIELD_NOT_IN_BATCH,
        )
        for field, is_given in given.items()
        if is_given
    ]


def checked_line(
    line: int,
    entry: EntryV1,
    *,
    licence: Licence,
    publisher_of: Callable[[str], str | None],
    max_quote_chars: int,
) -> EntryV1 | list[EntryError]:
    """The entry of ``line`` as a batch keeps it (its page as a reader types it), or what breaks
    the rules of a batch. ``licence`` is the one its importer declared, ``publisher_of`` gives
    the domain of the registered publisher of a page (None: none, or not over https), and
    ``max_quote_chars`` the longest quotation of words that keep their rights."""
    errors: list[EntryError] = []
    source = entry.source
    if source.kind not in BATCH_KINDS:
        errors.append(
            EntryError(
                line,
                "source.kind",
                "a tweet, an audio or a video is proposed through the contribution form",
                C.KIND_NOT_IN_BATCH,
            )
        )
    errors.extend(_fields_not_in_batch(line, entry))
    url = source.url
    if _is_x(url):
        errors.append(EntryError(line, _URL, "a page of X is not read in a batch", C.X_ADDRESS))
    elif _is_media_or_social(url):
        errors.append(
            EntryError(
                line,
                _URL,
                "a recording or a social post is proposed through the contribution form",
                C.KIND_NOT_IN_BATCH,
            )
        )
    else:
        try:
            url = public_page(source.url)
        except ProposalRefusedError as refused:
            errors.append(
                EntryError(line, _URL, str(refused), _ADDRESS_CODES.get(refused.reason, C.INVALID))
            )
    if source.license is not licence:
        errors.append(
            EntryError(
                line,
                "source.license",
                f"the batch is declared under {licence.value}",
                C.LICENCE_DIFFERS,
            )
        )
    elif licence is Licence.ALL_RIGHTS_RESERVED and len(entry.text) > max_quote_chars:
        errors.append(
            EntryError(
                line,
                "text",
                f"words that keep their rights are a quotation of {max_quote_chars} characters"
                " at most",
                C.TOO_LONG,
            )
        )
    if source.publisher_domain is not None and source.publisher_domain != publisher_of(url):
        errors.append(
            EntryError(
                line,
                "source.publisher_domain",
                "the publisher is the registered one of the page's address, or none",
                C.PUBLISHER_DIFFERS,
            )
        )
    if errors:
        return errors
    return entry.model_copy(update={"source": source.model_copy(update={"url": url})})


def ids_at_two_addresses(lines: Iterable[BatchLine]) -> list[EntryError]:
    """The lines that give the ID of a source an earlier line of the file gives to another
    address: a statement goes to the source its ID names, so the later line would be published
    under the earlier address."""
    first: dict[tuple[SourceKind, str], str] = {}
    errors: list[EntryError] = []
    for line in lines:
        source = line.entry.source
        if source.external_id is None:
            continue
        url = first.setdefault((source.kind, source.external_id), source.url)
        if url != source.url:
            errors.append(
                EntryError(
                    line.line,
                    "source.external_id",
                    "an earlier line gives this ID to another address",
                    C.SOURCE_ELSEWHERE_IN_FILE,
                )
            )
    return errors


@dataclass(frozen=True, slots=True)
class ContradictedWords:
    """Words a check found contradicted by their page (their text, or their speaker): of a
    proposal sent alone, or of a sampled line of a batch. A batch never publishes them."""

    wikidata_qid: str
    url: str
    text: str

    def key(self) -> tuple[str, str, str]:
        return words_key(self.wikidata_qid, self.url, self.text)


def page_key(url: str) -> str:
    """A page as the fetcher reads it: its address without its scheme (http and https serve
    one page)."""
    return url.split("://", 1)[-1]


def words_key(wikidata_qid: str, url: str, text: str) -> tuple[str, str, str]:
    """The same words of a person on a page: their typography, case and accents aside, the
    page whatever its scheme."""
    return (wikidata_qid, page_key(url), quote_fingerprint(text))


def entry_words(entry: EntryV1) -> tuple[str, str, str]:
    return words_key(entry.person.wikidata_qid, entry.source.url, entry.text)


def repeated_lines(lines: Iterable[BatchLine]) -> list[EntryError]:
    """The lines that repeat the words of an earlier line of the file: the same person, on the
    same page (whatever its scheme), with the same words (their typography, case and accents
    aside)."""
    seen: set[tuple[str, str, str]] = set()
    errors: list[EntryError] = []
    for line in lines:
        key = entry_words(line.entry)
        if key in seen:
            errors.append(
                EntryError(
                    line.line,
                    "text",
                    "an earlier line has the same words of the same person on this page",
                    C.REPEATED_IN_FILE,
                )
            )
        seen.add(key)
    return errors
