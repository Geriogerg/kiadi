# SPDX-License-Identifier: AGPL-3.0-or-later
"""Streaming reader of entry files (docs/11-format-entree.md §11.2). Fictional persons only."""

import json
from pathlib import Path
from typing import Any

import pytest

from paroles.adapters.sources.jsonl_reader import (
    EntryFileError,
    ReadLimits,
    iter_entries,
    validate_file,
)
from paroles.domain.entry_format import FORMAT_V1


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

    assert [(error.line, error.field) for error in errors] == [
        (2, "layer"),
        (3, None),
        (4, "source.license"),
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

    assert [(error.line, error.field) for error in errors] == [(1, None), (2, "layer")]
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
