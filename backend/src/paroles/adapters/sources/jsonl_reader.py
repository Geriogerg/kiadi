# SPDX-License-Identifier: AGPL-3.0-or-later
"""Streaming reader of entry files: JSON Lines of ``paroles.statement/1``.

Contract: docs/11-format-entree.md. The file is read line by line, never loaded whole, and every
limit of §11.2 is checked before a line is parsed: a hostile or broken file produces errors, never
a crash or an exhausted memory.
``validate_file`` reports every error (all-or-nothing import); ``iter_entries`` then yields the
entries of a file known to be valid.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from pydantic import ValidationError

from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS, EntryV1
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
class EntryError:
    """One problem in a file: its line (0 for the whole file), its field if any, the reason."""

    line: int
    field: str | None
    message: str

    def __str__(self) -> str:
        where = f"line {self.line}" + (f", field {self.field}" if self.field else "")
        return f"{where}: {self.message}"


@dataclass(frozen=True, slots=True)
class ValidationReport:
    entries: int
    errors: tuple[EntryError, ...] = field(default=())
    truncated: bool = False  # True when more errors exist than were reported

    @property
    def is_valid(self) -> bool:
        return not self.errors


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


_BLANK = object()


def _load(number: int, raw: bytes | None, limits: ReadLimits) -> object:
    """The parsed JSON of a line, or ``_BLANK``; raises ``_UnreadableLineError`` otherwise."""
    if raw is None:
        raise _UnreadableLineError(f"the line is longer than {limits.max_line_bytes} bytes")
    if number == 1 and raw.startswith(_BOM):
        raise _UnreadableLineError("the file starts with a byte order mark (BOM)")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _UnreadableLineError(f"not valid UTF-8 at byte {exc.start}") from exc
    if not text.strip():
        return _BLANK
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _UnreadableLineError(f"not valid JSON: {exc.msg} (column {exc.colno})") from exc
    except RecursionError as exc:
        raise _UnreadableLineError("the JSON is too deeply nested") from exc
    if _depth(data) > limits.max_depth:
        raise _UnreadableLineError(f"the JSON is nested deeper than {limits.max_depth}")
    return data


def _parse(number: int, raw: bytes | None, limits: ReadLimits) -> EntryV1 | list[EntryError] | None:
    """An entry, its errors, or None for a blank line."""
    try:
        data = _load(number, raw, limits)
    except _UnreadableLineError as exc:
        return [EntryError(number, None, str(exc))]
    if data is _BLANK:
        return None
    try:
        return EntryV1.model_validate(data, context={"max_text_chars": limits.max_text_chars})
    except ValidationError as exc:
        return [
            EntryError(number, ".".join(str(part) for part in error["loc"]) or None, error["msg"])
            for error in exc.errors(include_url=False, include_input=False)
        ]


def _entries(path: Path, limits: ReadLimits) -> Iterator[tuple[int, EntryV1 | list[EntryError]]]:
    with path.open("rb") as stream:
        for number, raw in _raw_lines(stream, limits.max_line_bytes):
            parsed = _parse(number, raw, limits)
            if parsed is not None:
                yield number, parsed


def _too_large(path: Path, limits: ReadLimits) -> EntryError | None:
    size = path.stat().st_size
    if size > limits.max_file_bytes:
        return EntryError(0, None, f"the file is {size} bytes, more than {limits.max_file_bytes}")
    return None


def validate_file(path: Path, limits: ReadLimits) -> ValidationReport:
    """Check every line; report every error (up to ``limits.max_errors``)."""
    if (too_large := _too_large(path, limits)) is not None:
        return ValidationReport(entries=0, errors=(too_large,))
    entries, errors = 0, list[EntryError]()
    for _number, parsed in _entries(path, limits):
        if isinstance(parsed, EntryV1):
            entries += 1
            continue
        errors.extend(parsed)
        if len(errors) >= limits.max_errors:
            return ValidationReport(entries, tuple(errors[: limits.max_errors]), truncated=True)
    return ValidationReport(entries, tuple(errors))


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
