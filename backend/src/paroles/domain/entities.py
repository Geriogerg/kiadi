# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core entities as immutable values. Each one checks its invariants when it is built.

Field names follow the data model of docs/03-architecture.md §3.4 and §3.7. Storage-only
columns (full-text vector, embedding) are left to the database adapter.
"""

import hashlib
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from types import MappingProxyType
from urllib.parse import urlsplit
from uuid import UUID

from paroles.domain.contribution import CheckOutcome, ContributionEvent, transition
from paroles.domain.dates import format_partial_date, truncate
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    AttributionMethod,
    AttributionStatus,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PersonStatus,
    PublisherKind,
    SourceKind,
    SpeakerRole,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import (
    ContributionId,
    PassageId,
    PersonId,
    PublisherId,
    SourceId,
    SpeakerAttributionId,
    StatementId,
    TranscriptId,
    UserId,
    VerificationCheckId,
)
from paroles.domain.x_addresses import X_HANDLE

_BCP47 = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{1,8})*$")
_WIKIDATA_QID = re.compile(r"^Q[1-9][0-9]*$")
_COUNTRY_CODE = re.compile(r"^[A-Z]{2}$")
_DOMAIN_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_HANDLE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,30}$")
_BOT_PREFIX = "bot:"

# Levels that mean "not verified enough to be shown": never public, never searchable.
_NOT_PUBLISHABLE = frozenset({VerificationLevel.PENDING, VerificationLevel.REJECTED})
# Contribution kinds that modify an existing record and therefore need a target.
_KINDS_WITH_TARGET = frozenset(
    {
        ContributionKind.CORRECT_STATEMENT,
        ContributionKind.FIX_ATTRIBUTION,
        ContributionKind.ADD_CONTEXT,
    }
)
# Attributions made by a person or read from the source's metadata involve no model.
_METHODS_WITHOUT_ENGINE = frozenset({AttributionMethod.MANUAL, AttributionMethod.METADATA})


# What a record writes around a speaker's name: a civility before it, a group or a function after.
_SPEAKER_EXTRAS = re.compile(
    r"^\s*(?:M\.|MM\.|Mmes?|Madame|Monsieur)\s+|\s*(?:\(.*|,.*)$", re.IGNORECASE
)


def _folded_name(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name.replace("\u2019", "'"))
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(letters.casefold().split())


def _require(condition: object, message: str) -> None:
    if not condition:
        raise InvariantViolationError(message)


def _require_text(value: str, name: str) -> None:
    _require(value.strip(), f"{name} must not be empty")


def _require_language(value: str, name: str = "language") -> None:
    _require(_BCP47.fullmatch(value), f"{name} must look like a BCP-47 tag, got {value!r}")


def _require_aware(value: datetime | None, name: str) -> None:
    _require(value is None or value.utcoffset() is not None, f"{name} must be timezone-aware (UTC)")


def _require_span(start: int | None, end: int | None, name: str) -> None:
    """A span is either absent or complete, non-negative and non-empty (start < end)."""
    if start is None and end is None:
        return
    _require(start is not None and end is not None, f"{name}_start and {name}_end go together")
    if start is not None and end is not None:
        _require(0 <= start < end, f"{name} span must satisfy 0 <= start < end")


def _require_ratio(value: float | None, name: str) -> None:
    _require(value is None or 0.0 <= value <= 1.0, f"{name} must be between 0 and 1")


def _require_partial(value: datetime | None, precision: DatePrecision | None, name: str) -> None:
    """A date and its precision go together; a coarse date never stores more than is known.

    A date known to the year or the month is the first instant (UTC) of that period. A date known
    to the day may carry a time of day.
    """
    _require((value is None) == (precision is None), f"{name} and {name}_precision go together")
    if value is None or precision is None or precision is DatePrecision.DAY:
        return
    first = truncate(value.astimezone(UTC).date(), precision)
    _require(
        value == datetime(first.year, first.month, first.day, tzinfo=UTC),
        f"{name} says more than is known: a {precision.value} is stored as its first instant (UTC)",
    )


def _partial_display(value: datetime | None, precision: DatePrecision | None) -> str | None:
    if value is None or precision is None:
        return None
    return format_partial_date(value.astimezone(UTC).date(), precision)


@dataclass(frozen=True, slots=True, kw_only=True)
class PersonAffiliation:
    """A party membership or a position held, bounded in time when the dates are known.

    For a party, ``org_*`` name the party and ``role`` is ``member``; for a position held,
    ``org_*`` name the position and ``role`` is ``position``. Dates come from an external
    directory and are not checked against each other.

    A date always comes with its precision. A date known to the year or the month is kept as the
    first day of that period; show it with ``start_display`` / ``end_display``, never directly.
    """

    org_label: str
    org_wikidata_qid: str | None = None
    role: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    source: str = "wikidata"
    start_precision: DatePrecision | None = None
    end_precision: DatePrecision | None = None

    def __post_init__(self) -> None:
        _require_text(self.org_label, "org_label")
        _require_text(self.source, "source")
        _require(
            self.org_wikidata_qid is None or _WIKIDATA_QID.fullmatch(self.org_wikidata_qid),
            "org_wikidata_qid must look like Q42",
        )
        for name in ("start", "end"):
            day: date | None = getattr(self, f"{name}_date")
            precision: DatePrecision | None = getattr(self, f"{name}_precision")
            _require(
                (day is None) == (precision is None),
                f"{name}_date and {name}_precision go together",
            )
            if day is not None and precision is not None:
                object.__setattr__(self, f"{name}_date", truncate(day, precision))

    def start_display(self) -> str | None:
        """The start with only its known parts (``2016``, ``2016-04``, ``2016-04-01``)."""
        if self.start_date is None or self.start_precision is None:
            return None
        return format_partial_date(self.start_date, self.start_precision)

    def end_display(self) -> str | None:
        """The end with only its known parts."""
        if self.end_date is None or self.end_precision is None:
            return None
        return format_partial_date(self.end_date, self.end_precision)

    def sort_key(self) -> tuple[str, str, str, str, date, date, str, str]:
        return (
            self.source,
            self.role or "",
            self.org_wikidata_qid or "",
            self.org_label,
            self.start_date or date.min,
            self.end_date or date.max,
            self.start_precision or "",
            self.end_precision or "",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Person:
    """A public figure. Private individuals are never stored.

    Affiliations are part of the person: changing them is a change to the person, recorded in
    its version history. They are kept in one fixed order, so two equal sets compare equal.

    Two kinds of other names are kept apart. ``search_aliases`` come from an external directory
    as they are (nicknames and misspellings included): they help a visitor find the person and
    serve nothing else. ``match_aliases`` are checked by a maintainer (``persons.yaml``).
    Deciding who said something must never rest on an unchecked name: see
    ``attribution_names``.

    Two lists of accounts on X, kept apart the same way (ADR-0034 point 15): ``x_accounts``
    were checked by a maintainer (``persons.yaml``), and only they make a tweet the person's;
    ``x_accounts_wikidata`` are Wikidata's (P2002, without the ones the maintainer excluded),
    shown, never trusted.
    """

    id: PersonId
    display_name: str
    kind: PersonKind
    layer: DataLayer
    wikidata_qid: str | None = None
    status: PersonStatus = PersonStatus.ACTIVE
    search_aliases: tuple[str, ...] = ()
    match_aliases: tuple[str, ...] = ()
    x_accounts: tuple[str, ...] = ()
    x_accounts_wikidata: tuple[str, ...] = ()
    country_codes: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    an_actor_ref: str | None = None
    senat_ref: str | None = None
    is_in_mvp_scope: bool = False
    created_by: UserId | None = None
    public_figure_basis: str | None = None
    affiliations: tuple[PersonAffiliation, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.display_name, "display_name")
        object.__setattr__(self, "affiliations", self.ordered(self.affiliations))
        if self.wikidata_qid is None:
            _require(
                self.status is PersonStatus.PROPOSED,
                "only a proposed person may lack a Wikidata QID",
            )
        else:
            _require(_WIKIDATA_QID.fullmatch(self.wikidata_qid), "wikidata_qid must look like Q42")
        for code in self.country_codes:
            _require(_COUNTRY_CODE.fullmatch(code), f"country code must be ISO 3166-1: {code!r}")
        for language in self.languages:
            _require_language(language, "languages")
        for alias in (*self.search_aliases, *self.match_aliases):
            _require_text(alias, "alias")
        for handle in (*self.x_accounts, *self.x_accounts_wikidata):
            _require(X_HANDLE.fullmatch(handle), f"not an X account: {handle!r}")

    def attribution_names(self) -> tuple[str, ...]:
        """The only names automatic speaker attribution may match a speaker label against.

        The display name and the curated aliases, never ``search_aliases``. Besides these names,
        attribution may use official identifiers only (``an_actor_ref``, ``senat_ref``).
        """
        return (self.display_name, *self.match_aliases)

    def is_named(self, label: str) -> bool:
        """Whether a record's speaker label names this person by one of its attribution names.

        The civility before the name (``M.``, ``Mme``…) and a group or a function after it (in
        parentheses, or after a comma) are left out; case, accents, spacing and the kind of
        apostrophe are ignored. A label holding only a title (``Mme la rapporteure``) names
        nobody.
        """
        wanted = _folded_name(_SPEAKER_EXTRAS.sub("", label))
        return bool(wanted) and wanted in {_folded_name(name) for name in self.attribution_names()}

    @staticmethod
    def ordered(affiliations: Iterable[PersonAffiliation]) -> tuple[PersonAffiliation, ...]:
        """Return the affiliations in the fixed order a person keeps them in."""
        return tuple(sorted(affiliations, key=PersonAffiliation.sort_key))


@dataclass(frozen=True, slots=True, kw_only=True)
class Publisher:
    """Who published a source; its trust tier drives the publication decision."""

    id: PublisherId
    name: str
    domain: str
    kind: PublisherKind
    trust_tier: TrustTier
    wikidata_qid: str | None = None
    allowlisted_for_av: bool = False

    def __post_init__(self) -> None:
        _require_text(self.name, "name")
        _require(_DOMAIN_NAME.fullmatch(self.domain), "domain must be a lowercase host name")
        _require(
            self.wikidata_qid is None or _WIKIDATA_QID.fullmatch(self.wikidata_qid),
            "wikidata_qid must look like Q42",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Source:
    """An original document or recording. A source always has a URL."""

    id: SourceId
    kind: SourceKind
    canonical_url: str
    layer: DataLayer
    origin: OriginKind
    publisher_id: PublisherId | None = None
    external_id: str | None = None
    title: str | None = None
    published_at: datetime | None = None
    language: str = "fr"
    license: str | None = None
    content_hash: str | None = None
    retrieved_at: datetime | None = None
    published_at_precision: DatePrecision | None = None

    def __post_init__(self) -> None:
        url = urlsplit(self.canonical_url)
        _require(
            url.scheme in {"http", "https"} and url.hostname,
            "canonical_url must be an absolute http(s) URL",
        )
        _require_language(self.language)
        _require_aware(self.published_at, "published_at")
        _require_aware(self.retrieved_at, "retrieved_at")
        _require_partial(self.published_at, self.published_at_precision, "published_at")

    def published_display(self) -> str | None:
        """The publication date with only its known parts; never show ``published_at`` directly."""
        return _partial_display(self.published_at, self.published_at_precision)


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceArchive:
    """A copy of a source kept against link rot.

    A Wayback Machine copy is public; an internal snapshot is private (``storage_key``) and is
    never linked to the public, whatever its ``archive_url``.
    """

    id: UUID
    source_id: SourceId
    provider: ArchiveProvider
    status: ArchiveStatus
    archive_url: str | None = None
    storage_key: str | None = None
    sha256: str | None = None
    captured_at: datetime | None = None

    def __post_init__(self) -> None:
        _require_aware(self.captured_at, "captured_at")

    @property
    def public_url(self) -> str | None:
        """The link the public may follow: only a Wayback Machine copy has one."""
        return self.archive_url if self.provider is ArchiveProvider.WAYBACK else None


@dataclass(frozen=True, slots=True, kw_only=True)
class Statement:
    """A continuous intervention of ONE person in ONE source: verbatim words only."""

    id: StatementId
    source_id: SourceId
    person_id: PersonId
    text: str
    language: str
    layer: DataLayer
    verification_level: VerificationLevel
    visibility: Visibility
    contribution_id: ContributionId
    contributor_id: UserId | None = None
    char_start: int | None = None
    char_end: int | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    spoken_at: datetime | None = None
    is_direct_quote: bool = True
    attribution_confidence: float | None = None
    current_revision: int = 1
    spoken_at_precision: DatePrecision | None = None
    # Identifier of the original record (a paragraph, a line) in the source, if it has one.
    source_record_id: str | None = None

    def __post_init__(self) -> None:
        _require(self.is_direct_quote, "a statement is always a direct quote, never a paraphrase")
        _require_text(self.text, "text")
        _require_language(self.language)
        _require(
            self.layer is not DataLayer.COMMUNITY or self.contributor_id is not None,
            "a community statement must name its contributor",
        )
        _require_span(self.char_start, self.char_end, "char")
        _require_span(self.start_ms, self.end_ms, "ms")
        _require_aware(self.spoken_at, "spoken_at")
        _require_partial(self.spoken_at, self.spoken_at_precision, "spoken_at")
        _require(
            self.source_record_id is None or self.source_record_id.strip(),
            "source_record_id must not be blank",
        )
        _require_ratio(self.attribution_confidence, "attribution_confidence")
        _require(self.current_revision >= 1, "current_revision starts at 1")
        _require(
            self.visibility is not Visibility.PUBLIC
            or self.verification_level not in _NOT_PUBLISHABLE,
            "a pending or rejected statement is never public",
        )

    def spoken_display(self) -> str | None:
        """The date with only its known parts; never show ``spoken_at`` directly."""
        return _partial_display(self.spoken_at, self.spoken_at_precision)

    @property
    def text_sha256(self) -> str:
        """Identifies the text of a statement that has no ``source_record_id`` (docs/11 §11.5)."""
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class Passage:
    """The search unit: a few sentences of a statement, with denormalized filter fields.

    ``char_start`` and ``char_end`` are positions in the statement's text; ``segmenter_version``
    names the rules that cut it (``paroles.domain.segmentation``).
    """

    id: PassageId
    statement_id: StatementId
    person_id: PersonId
    ordinal: int
    text: str
    language: str
    layer: DataLayer
    verification_level: VerificationLevel
    visibility: Visibility
    segmenter_version: str
    char_start: int | None = None
    char_end: int | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    prev_passage_id: PassageId | None = None
    next_passage_id: PassageId | None = None
    spoken_at: datetime | None = None

    def __post_init__(self) -> None:
        _require(self.ordinal >= 0, "ordinal must not be negative")
        _require_text(self.text, "text")
        _require_text(self.segmenter_version, "segmenter_version")
        _require_language(self.language)
        _require_span(self.char_start, self.char_end, "char")
        _require_span(self.start_ms, self.end_ms, "ms")
        _require_aware(self.spoken_at, "spoken_at")
        _require(
            self.visibility is not Visibility.PUBLIC
            or self.verification_level not in _NOT_PUBLISHABLE,
            "a passage of a pending or rejected statement is never searchable",
        )

    @property
    def is_public(self) -> bool:
        """Shown to the public; the search that opts in to unverifiable content filters on this."""
        return self.visibility is Visibility.PUBLIC

    @property
    def is_searchable(self) -> bool:
        """The default search filters on this: public, and not unverifiable (ADR-0009)."""
        return self.is_public and self.verification_level is not VerificationLevel.UNVERIFIABLE


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeakerAttribution:
    """Who a speaker label of a transcript is. Versioned: a change keeps its author and reason."""

    id: SpeakerAttributionId
    transcript_id: TranscriptId
    speaker_label: str
    role: SpeakerRole
    method: AttributionMethod
    person_id: PersonId | None = None
    engine: str | None = None
    engine_version: str | None = None
    prompt_version: str | None = None
    confidence: float | None = None
    evidence: Mapping[str, object] = field(default_factory=dict)
    status: AttributionStatus = AttributionStatus.PROPOSED
    validated_by: UserId | None = None
    validated_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "evidence", MappingProxyType(dict(self.evidence)))
        _require_text(self.speaker_label, "speaker_label")
        _require(
            self.method in _METHODS_WITHOUT_ENGINE
            or bool((self.engine or "").strip() and (self.engine_version or "").strip()),
            f"a {self.method.value} attribution names its engine and engine_version",
        )
        _require_ratio(self.confidence, "confidence")
        _require_aware(self.validated_at, "validated_at")
        _require(
            self.status is not AttributionStatus.VALIDATED
            or (self.validated_by is not None and self.validated_at is not None),
            "a validated attribution names who validated it, and when",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Contribution:
    """The single entry point of every change, from a bot or from a person."""

    id: ContributionId
    contributor_id: UserId
    kind: ContributionKind
    payload: Mapping[str, object]
    created_at: datetime
    payload_schema_version: int = 1
    status: ContributionStatus = ContributionStatus.SUBMITTED
    target_type: str | None = None
    target_id: UUID | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None
    # The batch a moderator accepted this proposal with (S37, ADR-0037), if any.
    batch_id: ContributionId | None = None

    def __post_init__(self) -> None:
        # Detach from the caller's dict so the contribution cannot change after creation.
        object.__setattr__(self, "payload", MappingProxyType(dict(self.payload)))
        _require(self.payload_schema_version >= 1, "payload_schema_version starts at 1")
        _require_aware(self.created_at, "created_at")
        _require_aware(self.decided_at, "decided_at")
        _require(
            (self.target_type is None) == (self.target_id is None),
            "target_type and target_id go together",
        )
        _require(
            self.kind not in _KINDS_WITH_TARGET or self.target_id is not None,
            f"a {self.kind.value} contribution needs a target",
        )
        _require(
            self.batch_id is None or self.kind is ContributionKind.ADD_STATEMENT,
            "only the proposal of a statement belongs to a batch",
        )

    def apply(self, event: ContributionEvent) -> "Contribution":
        """Return a copy in the status reached by ``event``.

        Raises:
            InvalidTransition: If the current status does not accept the event.
        """
        return replace(self, status=transition(self.status, event, kind=self.kind))


@dataclass(frozen=True, slots=True, kw_only=True)
class VerificationCheck:
    """One automatic check run on a contribution, with the engine that produced it."""

    id: VerificationCheckId
    contribution_id: ContributionId
    kind: CheckKind
    result: CheckResult
    engine: str
    engine_version: str
    created_at: datetime
    score: float | None = None
    details: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))
        _require_text(self.engine, "engine")
        _require_text(self.engine_version, "engine_version")
        _require_aware(self.created_at, "created_at")
        _require_ratio(self.score, "score")

    @property
    def outcome(self) -> CheckOutcome:
        """The part of this check that the publication decision needs."""
        return CheckOutcome(self.kind, self.result)

    @property
    def code(self) -> str | None:
        """The fixed code the check found (``details["code"]``), if it holds one."""
        code = self.details.get("code")
        return code if isinstance(code, str) else None


def profile_shown(kind: UserKind | None, *, public_profile: bool, deleted: bool) -> bool:
    """Whether the site shows a contributor's page for an account (S24, S25): a person's, with a
    public profile, or deleted (what it contributed stays public). Never a bot's nor an
    administrator's; ``kind`` None: no account."""
    return kind is UserKind.HUMAN and (public_profile or deleted)


@dataclass(frozen=True, slots=True, kw_only=True)
class AppUser:
    """An account: a person, an administrator, or an import bot (handle ``bot:<name>``)."""

    id: UserId
    kind: UserKind
    handle: str
    created_at: datetime
    roles: tuple[str, ...] = ()
    public_profile: bool = True
    deleted_at: datetime | None = None

    def __post_init__(self) -> None:
        is_bot = self.kind is UserKind.BOT
        _require(
            self.handle.startswith(_BOT_PREFIX) == is_bot,
            "the 'bot:' handle prefix is reserved for bots, and required for them",
        )
        _require(
            _HANDLE.fullmatch(self.handle.removeprefix(_BOT_PREFIX)),
            "handle must be 2 to 31 characters among a-z, 0-9, '_' and '-'",
        )
        _require_aware(self.created_at, "created_at")
        _require_aware(self.deleted_at, "deleted_at")

    @property
    def profile_shown(self) -> bool:
        """Whether the site shows this account's contributor page (``profile_shown``)."""
        return profile_shown(
            self.kind, public_profile=self.public_profile, deleted=self.deleted_at is not None
        )
