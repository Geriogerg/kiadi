# SPDX-License-Identifier: AGPL-3.0-or-later
"""Streaming reader of entry files: JSON Lines of ``paroles.statement/1``.

Contract: docs/11-format-entree.md. The file is read line by line, never loaded whole, and every
limit of §11.2 is checked before a line is parsed: a hostile or broken file produces errors, never
a crash or an exhausted memory.
``validate_file`` reports every error (all-or-nothing import); ``iter_entries`` then yields the
entries of a file known to be valid. ``read_stream`` does both in one reading, for the bytes of a
file uploaded on the site (S37): the same rules, the same errors, each with its fixed code.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from pydantic import ValidationError
from pydantic_core import ErrorDetails

from paroles.domain.entry_format import (
    DEFAULT_MAX_TEXT_CHARS,
    EntryError,
    EntryErrorCode,
    EntryV1,
    error_code,
)
from paroles.domain.errors import DomainError

_BOM = b"\xef\xbb\xbf"
_SKIP_CHUNK = 65_536


@dataclass(frozen=True, slots=True)
class ReadLimits:
    max_line_bytes: int = 1_000_000
    max_text_chars: int = DEFAULT_MAX_TEXT_CHARS
    max_depth: int = 5
    max_file_bytes: int = 2 * 1024**3
    max_errors: int = 1_000


@dataclass(frozen=True, slots=True)
class ValidationReport:
    entries: int
    errors: tuple[EntryError, ...] = field(default=())
    truncated: bool = False  # True when more errors exist than were reported

    @property
    def is_valid(self) -> bool:
        return not self.errors


@dataclass(frozen=True, slots=True)
class ReadEntries:
    """Every entry of a stream with its line, and the report of its errors."""

    entries: tuple[tuple[int, EntryV1], ...]
    report: ValidationReport


class EntryFileError(DomainError):
    """An entry file is not valid; iterate only over a file that ``validate_file`` accepted."""


def _depth(value: object) -> int:
    """Nesting depth of parsed JSON, without recursion."""
    deepest, stack = 0, [(value, 1)]
    while stack:
        item, depth = stack.pop()
        deepest = max(deepest, depth)
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
    return deepest


def _raw_lines(stream: BinaryIO, max_bytes: int) -> Iterator[tuple[int, bytes | None]]:
    """Yield (line number, bytes), or None for a line longer than ``max_bytes``."""
    number = 0
    while chunk := stream.readline(max_bytes + 2):
        number += 1
        if len(chunk.rstrip(b"\r\n")) > max_bytes:
            # Skip the rest of the line without holding it in memory.
            last = chunk
            while not last.endswith(b"\n"):
                last = stream.readline(_SKIP_CHUNK)
                if not last:
                    break
            yield number, None
        else:
            yield number, chunk


class _UnreadableLineError(Exception):
    """Why a line cannot even be parsed as JSON (internal to this module)."""

    def __init__(self, message: str, code: EntryErrorCode) -> None:
        super().__init__(message)
        self.code = code


_BLANK = object()


def _load(number: int, raw: bytes | None, limits: ReadLimits) -> object:
    """The parsed JSON of a line, or ``_BLANK``; raises ``_UnreadableLineError`` otherwise."""
    if raw is None:
        raise _UnreadableLineError(
            f"the line is longer than {limits.max_line_bytes} bytes", EntryErrorCode.LINE_TOO_LONG
        )
    if number == 1 and raw.startswith(_BOM):
        raise _UnreadableLineError(
            "the file starts with a byte order mark (BOM)", EntryErrorCode.BYTE_ORDER_MARK
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _UnreadableLineError(
            f"not valid UTF-8 at byte {exc.start}", EntryErrorCode.NOT_UTF8
        ) from exc
    if not text.strip():
        return _BLANK
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _UnreadableLineError(
            f"not valid JSON: {exc.msg} (column {exc.colno})", EntryErrorCode.NOT_JSON
        ) from exc
    except RecursionError as exc:
        raise _UnreadableLineError(
            "the JSON is too deeply nested", EntryErrorCode.TOO_DEEP
        ) from exc
    if _depth(data) > limits.max_depth:
        raise _UnreadableLineError(
            f"the JSON is nested deeper than {limits.max_depth}", EntryErrorCode.TOO_DEEP
        )
    return data


def _error(number: int, error: ErrorDetails) -> EntryError:
    """An error of the format. An unknown key was written by the sender, like a value: the field
    names the part that holds it, and the key stays apart (``EntryError.key``)."""
    loc = error["loc"]
    unknown = error["type"] == "extra_forbidden" and bool(loc)
    parts = loc[:-1] if unknown else loc
    return EntryError(
        number,
        ".".join(str(part) for part in parts) or None,
        error["msg"],
        error_code(error["type"]),
        key=str(loc[-1]) if unknown else None,
    )


def _parse(number: int, raw: bytes | None, limits: ReadLimits) -> EntryV1 | list[EntryError] | None:
    """An entry, its errors, or None for a blank line."""
    try:
        data = _load(number, raw, limits)
    except _UnreadableLineError as exc:
        return [EntryError(number, None, str(exc), exc.code)]
    if data is _BLANK:
        return None
    try:
        return EntryV1.model_validate(data, context={"max_text_chars": limits.max_text_chars})
    except ValidationError as exc:
        return [
            _error(number, error) for error in exc.errors(include_url=False, include_input=False)
        ]


def _parsed(
    stream: BinaryIO, limits: ReadLimits
) -> Iterator[tuple[int, EntryV1 | list[EntryError]]]:
    for number, raw in _raw_lines(stream, limits.max_line_bytes):
        parsed = _parse(number, raw, limits)
        if parsed is not None:
            yield number, parsed


def _entries(path: Path, limits: ReadLimits) -> Iterator[tuple[int, EntryV1 | list[EntryError]]]:
    with path.open("rb") as stream:
        yield from _parsed(stream, limits)


def _too_large_size(size: int, limits: ReadLimits) -> EntryError | None:
    if size > limits.max_file_bytes:
        return EntryError(
            0,
            None,
            f"the file is {size} bytes, more than {limits.max_file_bytes}",
            EntryErrorCode.FILE_TOO_LARGE,
        )
    return None


def _too_large(path: Path, limits: ReadLimits) -> EntryError | None:
    return _too_large_size(path.stat().st_size, limits)


def _read(
    parsed: Iterator[tuple[int, EntryV1 | list[EntryError]]], limits: ReadLimits, *, keep: bool
) -> ReadEntries:
    entries: list[tuple[int, EntryV1]] = []
    count, errors = 0, list[EntryError]()
    for number, item in parsed:
        if isinstance(item, EntryV1):
            count += 1
            if keep:
                entries.append((number, item))
            continue
        errors.extend(item)
        if len(errors) > limits.max_errors:  # an error beyond the cap: the report is cut
            report = ValidationReport(count, tuple(errors[: limits.max_errors]), truncated=True)
            return ReadEntries((), report)
    return ReadEntries(tuple(entries) if not errors else (), ValidationReport(count, tuple(errors)))


def validate_file(path: Path, limits: ReadLimits) -> ValidationReport:
    """Check every line; report every error (up to ``limits.max_errors``)."""
    if (too_large := _too_large(path, limits)) is not None:
        return ValidationReport(entries=0, errors=(too_large,))
    return _read(_entries(path, limits), limits, keep=False).report


def read_stream(stream: BinaryIO, limits: ReadLimits, *, size: int) -> ReadEntries:
    """Every entry of the ``size`` bytes of ``stream`` with its line, and every error (up to
    ``limits.max_errors``), as ``validate_file`` and ``iter_entries`` read a file of them. A
    stream with an error gives no entry."""
    if (too_large := _too_large_size(size, limits)) is not None:
        return ReadEntries((), ValidationReport(entries=0, errors=(too_large,)))
    return _read(_parsed(stream, limits), limits, keep=True)


def iter_entries(path: Path, limits: ReadLimits) -> Iterator[tuple[int, EntryV1]]:
    """Yield (line number, entry) of a valid file.

    Raises:
        EntryFileError: At the first invalid line (run ``validate_file`` first).
    """
    if (too_large := _too_large(path, limits)) is not None:
        raise EntryFileError(str(too_large))
    for number, parsed in _entries(path, limits):
        if not isinstance(parsed, EntryV1):
            raise EntryFileError(str(parsed[0]))
        yield number, parsed
