# SPDX-License-Identifier: AGPL-3.0-or-later
"""Streaming reader of entry files (docs/11-format-entree.md §11.2). Fictional persons only."""

import io
import json
from pathlib import Path
from typing import Any

import pytest

from paroles.adapters.sources.jsonl_reader import (
    EntryFileError,
    ReadLimits,
    iter_entries,
    read_stream,
    validate_file,
)
from paroles.domain.entry_format import FORMAT_V1, EntryErrorCode


def entry(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "format": FORMAT_V1,
        "person": {"wikidata_qid": "Q123456789"},
        "text": "Texte d'exemple, inventé pour le test.",
        "language": "fr",
        "source": {
            "url": "https://exemple.example/a",
            "kind": "speech_text",
            "license": "etalab-2.0",
        },
        "attribution": {"method": "manual"},
        "provenance": {
            "adapter": "manual",
            "adapter_version": "1",
            "retrieved_at": "2026-12-02T10:00:00+00:00",
        },
    }
    return data | overrides


def line(data: dict[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def write(tmp_path: Path, *lines: bytes, newline: bytes = b"\n") -> Path:
    path = tmp_path / "entries.jsonl"
    path.write_bytes(newline.join(lines) + newline)
    return path


def test_a_valid_file_is_read_with_its_line_numbers(tmp_path: Path) -> None:
    path = write(tmp_path, line(entry()), b"", b"   ", line(entry(text="Autre texte.")))

    report = validate_file(path, ReadLimits())
    read = list(iter_entries(path, ReadLimits()))

    assert report.errors == ()
    assert report.entries == 2
    assert [number for number, _ in read] == [1, 4]
    assert read[1][1].text == "Autre texte."


def test_windows_line_endings_are_accepted(tmp_path: Path) -> None:
    path = write(tmp_path, line(entry()), line(entry()), newline=b"\r\n")

    assert validate_file(path, ReadLimits()).entries == 2


def test_every_error_is_reported_with_its_line_field_and_reason(tmp_path: Path) -> None:
    bad_licence = entry()
    bad_licence["source"] = bad_licence["source"] | {"license": "proprietary"}
    path = write(
        tmp_path,
        line(entry()),
        line(entry(layer="curated")),
        b"{not json",
        line(bad_licence),
    )

    errors = validate_file(path, ReadLimits()).errors

    # An unknown key is apart from the part that holds it: the site never sends it back (S37).
    assert [(error.line, error.field, error.code) for error in errors] == [
        (2, None, EntryErrorCode.UNKNOWN_FIELD),
        (3, None, EntryErrorCode.NOT_JSON),
        (4, "source.license", EntryErrorCode.NOT_ALLOWED),
    ]
    assert all(error.message for error in errors)


def test_a_file_with_an_error_cannot_be_iterated(tmp_path: Path) -> None:
    path = write(tmp_path, line(entry()), b"[]")

    with pytest.raises(EntryFileError, match="line 2"):
        list(iter_entries(path, ReadLimits()))


def test_a_byte_order_mark_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, b"\xef\xbb\xbf" + line(entry()))

    errors = validate_file(path, ReadLimits()).errors

    assert [(error.line, error.field) for error in errors] == [(1, None)]
    assert "BOM" in errors[0].message


def test_invalid_utf8_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, line(entry()).replace(b"Texte", b"T\xe9xte"))

    assert [error.line for error in validate_file(path, ReadLimits()).errors] == [1]


def test_a_too_long_line_is_refused_and_the_next_lines_are_still_read(tmp_path: Path) -> None:
    long_line = line(entry(text="a" * 5_000))
    path = write(tmp_path, long_line, line(entry(layer="x")))

    errors = validate_file(path, ReadLimits(max_line_bytes=1_000)).errors

    assert [(error.line, error.code) for error in errors] == [
        (1, EntryErrorCode.LINE_TOO_LONG),
        (2, EntryErrorCode.UNKNOWN_FIELD),
    ]
    assert "longer than" in errors[0].message


def test_the_text_limit_comes_from_the_read_limits(tmp_path: Path) -> None:
    path = write(tmp_path, line(entry(text="a" * 50)))

    errors = validate_file(path, ReadLimits(max_text_chars=10)).errors

    assert [(error.line, error.field) for error in errors] == [(1, "text")]


@pytest.mark.parametrize("depth", [6, 100_000])
def test_a_too_deeply_nested_line_is_refused_without_crashing(tmp_path: Path, depth: int) -> None:
    nested = b"[" * depth + b"]" * depth
    path = write(tmp_path, nested)

    errors = validate_file(path, ReadLimits(max_depth=5, max_line_bytes=1_000_000)).errors

    assert [error.line for error in errors] == [1]
    assert "nested" in errors[0].message


def test_a_too_large_file_is_refused_before_reading(tmp_path: Path) -> None:
    path = write(tmp_path, line(entry()))

    errors = validate_file(path, ReadLimits(max_file_bytes=10)).errors

    assert [(error.line, error.field) for error in errors] == [(0, None)]


def test_the_number_of_reported_errors_is_capped(tmp_path: Path) -> None:
    path = write(tmp_path, *[b"{}"] * 50)

    report = validate_file(path, ReadLimits(max_errors=10))

    assert len(report.errors) == 10
    assert report.truncated is True


# S37: a file uploaded on the site is read by the same code as `paroles import`, from its bytes.
# Review of S37a: a report is cut only when an error lies beyond its cap; exactly the cap of
# errors is the whole report (the site would else ask to send the file again for more).
def test_a_report_of_exactly_the_cap_is_not_cut(tmp_path: Path) -> None:
    exactly = validate_file(write(tmp_path, *[b"{"] * 10), ReadLimits(max_errors=10))
    beyond = validate_file(write(tmp_path, *[b"{"] * 11), ReadLimits(max_errors=10))

    assert (len(exactly.errors), exactly.truncated) == (10, False)
    assert (len(beyond.errors), beyond.truncated) == (10, True)


def test_bytes_are_read_and_reported_like_a_file(tmp_path: Path) -> None:
    unknown = entry()
    unknown["source"] = {**unknown["source"], "license": "inconnue"}
    data = (
        line(entry())
        + b"\r\n\n"
        + line(entry(text="Autre texte."))
        + b"\n"
        + b"{pas du json\n"
        + b"\xff\xfe\n"
        + line(unknown)
        + b"\n"
        + b"x" * 300
        + b"\n"
        + line(entry(text="Après la ligne trop longue."))
        + b"\n"
    )
    path = tmp_path / "entries.jsonl"
    path.write_bytes(data)
    limits = ReadLimits(max_line_bytes=200 * 4)

    read = read_stream(io.BytesIO(data), limits, size=len(data))

    assert read.report == validate_file(path, limits)
    assert read.report.entries == 3
    # A stream with an error gives no entry: the whole file is refused.
    assert read.entries == ()
    good = tmp_path / "good.jsonl"
    good.write_bytes(line(entry()) + b"\n\n" + line(entry(text="Autre texte.")) + b"\n")
    from_bytes = read_stream(io.BytesIO(good.read_bytes()), limits, size=good.stat().st_size)
    assert list(from_bytes.entries) == list(iter_entries(good, limits))
    # A byte order mark and bytes past the size are refused as a file refuses them.
    bom = b"\xef\xbb\xbf" + line(entry()) + b"\n"
    assert [
        error.code for error in read_stream(io.BytesIO(bom), limits, size=len(bom)).report.errors
    ] == [EntryErrorCode.BYTE_ORDER_MARK]
    too_large = read_stream(io.BytesIO(data), ReadLimits(max_file_bytes=10), size=len(data))
    assert [(error.line, error.code) for error in too_large.report.errors] == [
        (0, EntryErrorCode.FILE_TOO_LARGE)
    ]
    assert too_large.entries == ()


def test_every_error_has_a_closed_code_and_never_a_value_nor_an_unknown_key(
    tmp_path: Path,
) -> None:
    marker = "marqueur-de-test-7f3a"
    with_key = entry()
    with_key["source"] = {**with_key["source"], f"cle-{marker}": marker}
    missing = entry()
    del missing["language"]
    lines = [
        line(with_key),  # 1: a key the format does not have
        line(missing),  # 2
        line(entry(language="français")),  # 3: a value that is not a language tag
        line(entry(text="Un mot \u202e caché.")),  # 4
        line(entry(format=f"autre/{marker}")),  # 5
        b'{"a": ' * 8 + b"1" + b"}" * 8,  # 6
        b"[1, 2",  # 7
    ]
    path = write(tmp_path, *lines)

    report = validate_file(path, ReadLimits())

    codes = {(error.line, error.field, error.code) for error in report.errors}
    assert (1, "source", EntryErrorCode.UNKNOWN_FIELD) in codes
    assert (2, "language", EntryErrorCode.MISSING) in codes
    assert (3, "language", EntryErrorCode.INVALID) in codes
    assert (4, "text", EntryErrorCode.HIDDEN_CHARACTER) in codes
    assert (5, "format", EntryErrorCode.NOT_ALLOWED) in codes
    assert (6, None, EntryErrorCode.TOO_DEEP) in codes
    assert (7, None, EntryErrorCode.NOT_JSON) in codes
    for error in report.errors:
        assert isinstance(error.code, EntryErrorCode)
        assert marker not in error.message
        assert marker not in (error.field or "")
    # Only the command line names the key it did not know.
    assert [error.key for error in report.errors if error.key] == [f"cle-{marker}"]
    assert [str(error) for error in report.errors if error.line == 1] == [
        f"line 1, field source.cle-{marker}: Extra inputs are not permitted"
    ]
