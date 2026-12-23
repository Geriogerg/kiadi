# SPDX-License-Identifier: AGPL-3.0-or-later
"""The entry format ``paroles.statement/1``: the one way statements enter the database.

Contract: docs/11-format-entree.md (ADR-0011). One entry is the words of ONE person in ONE source,
verbatim, with where they come from. An entry never says how much to trust it: the verification
level, the layer and the visibility are decided by the pipeline, so those fields do not exist here
and an unknown field is refused.
"""

import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from paroles.domain.dates import format_partial_date
from paroles.domain.enums import AttributionMethod, DatePrecision, SourceKind

FORMAT_V1 = "paroles.statement/1"
DEFAULT_MAX_TEXT_CHARS = 100_000
_SHORT_TEXT_CHARS = 2_048


class Licence(StrEnum):
    """What may be republished. Unknown means the entry is refused (docs/11-format-entree.md)."""

    ETALAB_2_0 = "etalab-2.0"
    CC_BY_4_0 = "cc-by-4.0"
    CC_BY_SA_4_0 = "cc-by-sa-4.0"
    CC0_1_0 = "cc0-1.0"
    ALL_RIGHTS_RESERVED = "all-rights-reserved"


# --- Text that is safe to store and show ------------------------------------------------------

# Characters that change what a text appears to say without being seen: direction marks and
# overrides, zero-width characters. Written as code points: they must never sit in source code.
_DIRECTION_MARKS = frozenset(
    {0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)}
)
_ZERO_WIDTH = frozenset({0x200B, 0x200C, 0x200D, 0xFEFF})
_ALLOWED_CONTROLS = frozenset({0x09, 0x0A})  # tab and line feed


# C0 controls, DEL and C1 controls.
_CONTROLS = frozenset({*range(0x00, 0x20), *range(0x7F, 0xA0)})


# The types of the errors a contribution names in a fixed word (domain/contribution_entry.py).
HIDDEN_CHARACTER = "hidden_character"
TEXT_TOO_LONG = "text_too_long"


def _is_hidden(code_point: int) -> bool:
    if code_point in _ALLOWED_CONTROLS:
        return False
    return code_point in _CONTROLS or code_point in _DIRECTION_MARKS or code_point in _ZERO_WIDTH


def remove_hidden(value: str) -> str:
    """``value`` without the hidden or control characters §11.6 refuses, in NFC."""
    kept = "".join(character for character in value if not _is_hidden(ord(character)))
    return unicodedata.normalize("NFC", kept)


def _safe_text(value: str) -> str:
    """Normalise to NFC and refuse hidden or control characters (§11.6). Markup stays text."""
    value = unicodedata.normalize("NFC", value)
    for character in value:
        if _is_hidden(ord(character)):
            raise PydanticCustomError(
                HIDDEN_CHARACTER,
                "contains the hidden or control character U+{code}",
                {"code": f"{ord(character):04X}"},
            )
    return value


def _http_url(value: str) -> str:
    if any(character.isspace() for character in value):
        raise ValueError("a URL contains no space")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("must be an absolute http(s) URL")
    return value


ShortText = Annotated[
    str,
    StringConstraints(min_length=1, max_length=_SHORT_TEXT_CHARS),
    AfterValidator(_safe_text),
]
VerbatimText = Annotated[str, StringConstraints(min_length=1), AfterValidator(_safe_text)]
HttpUrlText = Annotated[
    str,
    StringConstraints(min_length=1, max_length=_SHORT_TEXT_CHARS),
    AfterValidator(_safe_text),
    AfterValidator(_http_url),
]
# ASCII digits only: \d would also accept digits of other scripts.
Qid = Annotated[str, StringConstraints(pattern=r"^Q[1-9][0-9]*$")]
LanguageTag = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{1,8})*$")]
_LABEL = r"[a-z0-9]([a-z0-9-]*[a-z0-9])?"
DomainName = Annotated[str, StringConstraints(pattern=rf"^{_LABEL}(\.{_LABEL})+$")]
AdapterName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
Offset = Annotated[int, Field(strict=True, ge=0)]
Timestamp = Annotated[
    AwareDatetime, PlainSerializer(lambda value: value.isoformat(), return_type=str)
]


# --- Dates known to the year, the month or the day --------------------------------------------


@dataclass(frozen=True, slots=True)
class PartialDate:
    """A date stored as the first day of its period, with how much of it is known."""

    day: date
    precision: DatePrecision

    def written(self) -> str:
        return format_partial_date(self.day, self.precision)


_PARTIAL_DATE = re.compile(r"^([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?$")


def _parse_partial_date(value: object) -> PartialDate:
    if isinstance(value, PartialDate):
        return value
    match = _PARTIAL_DATE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("a date is written YYYY, YYYY-MM or YYYY-MM-DD")
    year, month, day = match.groups()
    try:
        parsed = date(int(year), int(month or 1), int(day or 1))
    except ValueError as exc:
        raise ValueError("not a calendar date") from exc
    if day:
        return PartialDate(parsed, DatePrecision.DAY)
    return PartialDate(parsed, DatePrecision.MONTH if month else DatePrecision.YEAR)


PartialDateText = Annotated[
    PartialDate,
    BeforeValidator(_parse_partial_date),
    PlainSerializer(lambda value: value.written(), return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": _PARTIAL_DATE.pattern,
            "description": "YYYY, YYYY-MM or YYYY-MM-DD: the form gives the precision.",
        }
    ),
]


# --- The entry --------------------------------------------------------------------------------


class EntryErrorCode(StrEnum):
    """Why a file or one of its lines is refused, in a fixed word: the site says it in plain
    French (S37); the command line prints the message."""

    # The file, or a line that cannot be read.
    FILE_TOO_LARGE = "file_too_large"
    LINE_TOO_LONG = "line_too_long"
    BYTE_ORDER_MARK = "byte_order_mark"
    NOT_UTF8 = "not_utf8"
    NOT_JSON = "not_json"
    TOO_DEEP = "too_deep"
    # A field of an entry.
    MISSING = "missing"
    UNKNOWN_FIELD = "unknown_field"
    NOT_ALLOWED = "not_allowed"  # a value outside the format's list (a licence, a kind...)
    EMPTY = "empty"
    TOO_LONG = "too_long"
    HIDDEN_CHARACTER = "hidden_character"
    INVALID = "invalid"
    # The persons of the database.
    UNKNOWN_PERSON = "unknown_person"
    # The rules of a batch uploaded on the site (S37, ADR-0037).
    NOT_A_PAGE = "not_a_page"
    NOT_PUBLIC = "not_public"
    CREDENTIALS = "credentials"
    X_ADDRESS = "x_address"
    KIND_NOT_IN_BATCH = "kind_not_in_batch"
    FIELD_NOT_IN_BATCH = "field_not_in_batch"
    LICENCE_DIFFERS = "licence_differs"
    SOURCE_LICENCE_DIFFERS = "source_licence_differs"
    SOURCE_KIND_DIFFERS = "source_kind_differs"
    PUBLISHER_DIFFERS = "publisher_differs"
    SOURCE_ELSEWHERE = "source_elsewhere"
    SOURCE_ELSEWHERE_IN_FILE = "source_elsewhere_in_file"
    REPEATED_IN_FILE = "repeated_in_file"
    # The whole file.
    TOO_MANY_ENTRIES = "too_many_entries"
    NO_ENTRY = "no_entry"
    TOO_MANY_ERRORS = "too_many_errors"


# The code of a field the format refused, by the type of its error: anything else is invalid.
_CODE_OF_TYPE = {
    "missing": EntryErrorCode.MISSING,
    "extra_forbidden": EntryErrorCode.UNKNOWN_FIELD,
    "literal_error": EntryErrorCode.NOT_ALLOWED,
    "enum": EntryErrorCode.NOT_ALLOWED,
    "string_too_short": EntryErrorCode.EMPTY,
    "string_too_long": EntryErrorCode.TOO_LONG,
    TEXT_TOO_LONG: EntryErrorCode.TOO_LONG,
    HIDDEN_CHARACTER: EntryErrorCode.HIDDEN_CHARACTER,
}


def error_code(error_type: str) -> EntryErrorCode:
    """The code of a field the format refused with an error of ``error_type`` (pydantic's)."""
    return _CODE_OF_TYPE.get(error_type, EntryErrorCode.INVALID)


@dataclass(frozen=True, slots=True)
class EntryError:
    """One problem in an entry file: its line (0: the whole file), its field if any, the reason,
    and the reason as a fixed word. A key the format does not have is ``key``, apart from
    ``field`` (the part that holds it): the command line prints it, the site never sends back
    what a sender wrote (S37)."""

    line: int
    field: str | None
    message: str
    code: EntryErrorCode = EntryErrorCode.INVALID
    key: str | None = None

    def __str__(self) -> str:
        named = ".".join(part for part in (self.field, self.key) if part)
        where = f"line {self.line}" + (f", field {named}" if named else "")
        return f"{where}: {self.message}"


class _Part(BaseModel):
    # Unknown keys are refused at every level: a typo must not be silently ignored, and a file
    # must not be able to slip in a field the format does not have. An error names the rule and
    # the field, never the value: an entry may come from a form of the site (S20).
    model_config = ConfigDict(
        frozen=True, extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )


class PersonRef(_Part):
    """The person, by Wikidata ID only: resolving a name is the adapter's job."""

    wikidata_qid: Qid


class SourceRef(_Part):
    url: HttpUrlText
    kind: SourceKind
    external_id: ShortText | None = None
    title: ShortText | None = None
    published_at: PartialDateText | None = None
    # The trust given to a publisher comes from the registry only, never from the file.
    publisher_domain: DomainName | None = None
    license: Licence


class Locator(_Part):
    """Where the words are in the source: characters of its text, or milliseconds of its media."""

    char_start: Offset | None = None
    char_end: Offset | None = None
    start_ms: Offset | None = None
    end_ms: Offset | None = None

    @model_validator(mode="after")
    def _pairs_are_complete_and_ordered(self) -> Self:
        for name, start, end in (
            ("char", self.char_start, self.char_end),
            ("ms", self.start_ms, self.end_ms),
        ):
            if (start is None) != (end is None):
                raise ValueError(f"the {name} start and end go together")
            if start is not None and end is not None and start >= end:
                raise ValueError(f"the {name} start must be before its end")
        return self


class Attribution(_Part):
    """How the person was identified as the speaker."""

    method: AttributionMethod
    evidence: ShortText | None = None


class Provenance(_Part):
    adapter: AdapterName
    adapter_version: ShortText
    source_record_id: ShortText | None = None
    retrieved_at: Timestamp


class EntryV1(_Part):
    """One statement: the words of one person in one source (``paroles.statement/1``).

    Fields are declared in the order of the spec's example, which is the order of an export.
    """

    model_config = ConfigDict(title=FORMAT_V1)

    format: Literal["paroles.statement/1"]
    person: PersonRef
    text: VerbatimText
    language: LanguageTag
    spoken_at: PartialDateText | None = None
    source: SourceRef
    locator: Locator | None = None
    attribution: Attribution
    provenance: Provenance

    @field_validator("text")
    @classmethod
    def _within_the_length_limit(cls, value: str, info: ValidationInfo) -> str:
        context: dict[str, Any] = info.context or {}
        limit = int(context.get("max_text_chars", DEFAULT_MAX_TEXT_CHARS))
        if len(value) > limit:
            raise PydanticCustomError(
                TEXT_TOO_LONG, "the text is longer than {limit} characters", {"limit": limit}
            )
        return value

    def to_json_dict(self) -> dict[str, Any]:
        """The entry as written in a file; absent optional fields are left out."""
        data: dict[str, Any] = self.model_dump(mode="json", exclude_none=True)
        return data


def stored_entry(data: object) -> EntryV1:
    """An entry the site validated once (a proposal, a line of a batch, or one rebuilt from
    them with what their source shows), read again whatever the longest text the server allows
    now: it passed the limit of its day.

    Raises:
        pydantic.ValidationError: If ``data`` is not an entry of the format.
    """
    return EntryV1.model_validate(data, context={"max_text_chars": sys.maxsize})


def json_schema_text() -> str:
    """The published JSON Schema of the format (docs/schemas/statement-1.json)."""
    schema = EntryV1.model_json_schema(mode="validation")
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


__all__ = [
    "FORMAT_V1",
    "Attribution",
    "EntryError",
    "EntryErrorCode",
    "EntryV1",
    "Licence",
    "Locator",
    "PartialDate",
    "PersonRef",
    "Provenance",
    "SourceRef",
    "json_schema_text",
]
