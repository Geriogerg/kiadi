# SPDX-License-Identifier: AGPL-3.0-or-later
"""The entry format paroles.statement/1 (docs/11-format-entree.md). Fictional persons only."""

import contextlib
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from paroles.domain.entry_format import (
    FORMAT_V1,
    EntryV1,
    Licence,
    PartialDate,
    json_schema_text,
)
from paroles.domain.enums import AttributionMethod, DatePrecision, SourceKind

SCHEMA_FILE = Path(__file__).resolve().parents[4] / "docs" / "schemas" / "statement-1.json"


def entry_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "format": FORMAT_V1,
        "person": {"wikidata_qid": "Q123456789"},
        "text": "Texte d'exemple : ces mots sont inventés pour illustrer le format.",
        "language": "fr",
        "spoken_at": "2026-11-26",
        "source": {
            "url": "https://exemple.example/compte-rendu/42",
            "kind": "parliament_record",
            "external_id": "CR-42",
            "title": "Compte rendu de la séance n° 42",
            "published_at": "2026-11-28",
            "publisher_domain": "exemple.example",
            "license": "etalab-2.0",
        },
        "locator": {"char_start": 1200, "char_end": 1266, "start_ms": 959100, "end_ms": 991400},
        "attribution": {"method": "metadata", "evidence": "id_acteur=PA000000"},
        "provenance": {
            "adapter": "an-syceron",
            "adapter_version": "1",
            "source_record_id": "4239899",
            "retrieved_at": "2026-12-02T10:00:00+00:00",
        },
    }
    return data | overrides


def with_nested(section: str, **overrides: Any) -> dict[str, Any]:
    data = entry_data()
    data[section] = data[section] | overrides
    return data


def parse(data: dict[str, Any]) -> EntryV1:
    return EntryV1.model_validate(data)


def error_locations(error: ValidationError) -> set[str]:
    return {".".join(str(part) for part in item["loc"]) for item in error.errors()}


def refused(data: dict[str, Any]) -> set[str]:
    with pytest.raises(ValidationError) as caught:
        parse(data)
    return error_locations(caught.value)


# --- A valid entry ---------------------------------------------------------------------------


def test_a_complete_entry_is_read() -> None:
    entry = parse(entry_data())

    assert entry.person.wikidata_qid == "Q123456789"
    assert entry.source.kind is SourceKind.PARLIAMENT_RECORD
    assert entry.source.license is Licence.ETALAB_2_0
    assert entry.attribution.method is AttributionMethod.METADATA
    assert entry.provenance.retrieved_at == datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
    assert entry.locator is not None
    assert (entry.locator.start_ms, entry.locator.end_ms) == (959100, 991400)


def test_a_minimal_entry_is_read() -> None:
    data = entry_data()
    for optional in ("spoken_at", "locator"):
        del data[optional]
    data["source"] = {
        "url": "https://exemple.example/a",
        "kind": "speech_text",
        "license": "cc-by-4.0",
    }
    data["attribution"] = {"method": "manual"}
    data["provenance"] = {
        "adapter": "manual",
        "adapter_version": "1",
        "retrieved_at": "2026-12-02T10:00:00Z",
    }

    entry = parse(data)

    assert entry.spoken_at is None
    assert entry.locator is None
    assert entry.source.external_id is None


@pytest.mark.parametrize(
    ("written", "day", "precision"),
    [
        ("2016", date(2016, 1, 1), DatePrecision.YEAR),
        ("2016-04", date(2016, 4, 1), DatePrecision.MONTH),
        ("2016-04-09", date(2016, 4, 9), DatePrecision.DAY),
    ],
)
def test_the_written_form_of_a_date_gives_its_precision(
    written: str, day: date, precision: DatePrecision
) -> None:
    entry = parse(entry_data(spoken_at=written))

    assert entry.spoken_at == PartialDate(day, precision)
    assert entry.spoken_at.written() == written


@pytest.mark.parametrize(
    "written", ["16", "2016-4", "2016-13", "2016-02-30", "2016-04-09T10:00:00", "09/04/2016", ""]
)
def test_a_date_in_another_form_is_refused(written: str) -> None:
    assert refused(entry_data(spoken_at=written)) == {"spoken_at"}


def test_an_entry_writes_back_as_it_was_read() -> None:
    data = entry_data()

    assert parse(data).to_json_dict() == data


# --- Refused entries -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing",
    ["format", "person", "text", "language", "source", "attribution", "provenance"],
)
def test_a_required_field_is_needed(missing: str) -> None:
    data = entry_data()
    del data[missing]

    assert missing in refused(data)


@pytest.mark.parametrize(
    ("section", "missing"),
    [
        ("source", "url"),
        ("source", "kind"),
        ("source", "license"),
        ("attribution", "method"),
        ("provenance", "adapter"),
        ("provenance", "adapter_version"),
        ("provenance", "retrieved_at"),
    ],
)
def test_a_required_nested_field_is_needed(section: str, missing: str) -> None:
    data = entry_data()
    del data[section][missing]

    assert f"{section}.{missing}" in refused(data)


@pytest.mark.parametrize("field", ["verification_level", "layer", "visibility", "trust_tier"])
def test_a_file_never_says_how_much_to_trust_it(field: str) -> None:
    assert field in refused(entry_data(**{field: "official"}))


def test_an_unknown_field_is_refused_at_every_level() -> None:
    assert refused(entry_data(txt="typo")) == {"txt"}
    assert refused(with_nested("source", licence="etalab-2.0")) == {"source.licence"}
    assert refused(with_nested("person", display_name="Personne Exemple")) == {
        "person.display_name"
    }


def test_the_format_version_must_be_exact() -> None:
    assert refused(entry_data(format="paroles.statement/2")) == {"format"}


@pytest.mark.parametrize("qid", ["Personne Exemple", "Q0123", "q42", "Q", ""])
def test_a_person_is_named_by_wikidata_id_only(qid: str) -> None:
    assert refused(with_nested("person", wikidata_qid=qid)) == {"person.wikidata_qid"}


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("source", "license", "proprietary"),
        ("source", "kind", "tweet"),
        ("attribution", "method", "guess"),
        ("source", "url", "ftp://exemple.example/a"),
        ("source", "url", "/relative/path"),
        ("source", "url", "https://"),
        ("source", "url", "https://exemple.example/a b"),
        ("source", "publisher_domain", "Exemple.Example"),
        ("provenance", "adapter", "An Syceron"),
        ("provenance", "retrieved_at", "2026-12-02T10:00:00"),
    ],
)
def test_closed_lists_and_formats_are_enforced(section: str, field: str, value: str) -> None:
    assert refused(with_nested(section, **{field: value})) == {f"{section}.{field}"}


@pytest.mark.parametrize("language", ["français", "FR", "f", ""])
def test_a_language_is_a_bcp47_tag(language: str) -> None:
    assert refused(entry_data(language=language)) == {"language"}


@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_a_text_is_never_empty(text: str) -> None:
    assert refused(entry_data(text=text)) == {"text"}


def test_a_text_longer_than_the_limit_is_refused() -> None:
    data = entry_data(text="a" * 11)

    with pytest.raises(ValidationError) as caught:
        EntryV1.model_validate(data, context={"max_text_chars": 10})

    assert error_locations(caught.value) == {"text"}


@pytest.mark.parametrize(
    "locator",
    [
        {"char_start": 10},
        {"end_ms": 5},
        {"char_start": 10, "char_end": 10},
        {"start_ms": 5, "end_ms": 4},
        {"char_start": -1, "char_end": 4},
        {"line": 4},
    ],
)
def test_a_locator_pair_is_complete_and_ordered(locator: dict[str, int]) -> None:
    locations = refused(entry_data(locator=locator))

    assert locations
    assert all(location.startswith("locator") for location in locations)


# --- Content security (docs/11-format-entree.md §11.6) ----------------------------------------


def test_a_text_is_normalised_to_nfc() -> None:
    decomposed = "Re" + chr(0x0301) + "gion"  # "e" followed by a combining acute accent

    assert parse(entry_data(text=decomposed)).text == "R" + chr(0x00E9) + "gion"


# Code points, never literal characters: invisible characters must not sit in source code.
HIDDEN = {
    "nul": 0x0000,
    "bell": 0x0007,
    "carriage_return": 0x000D,  # a line break is a line feed only
    "delete": 0x007F,
    "c1_control": 0x0085,
    "right_to_left_override": 0x202E,
    "left_to_right_isolate": 0x2066,
    "left_to_right_mark": 0x200E,
    "arabic_letter_mark": 0x061C,
    "zero_width_space": 0x200B,
    "zero_width_joiner": 0x200D,
    "zero_width_no_break_space": 0xFEFF,
}
KEPT = {
    "line_feed": 0x000A,
    "tab": 0x0009,
    "no_break_space": 0x00A0,
    "narrow_no_break_space": 0x202F,
}


@pytest.mark.parametrize("code_point", HIDDEN.values(), ids=HIDDEN.keys())
def test_hidden_characters_are_refused_in_every_text_field(code_point: int) -> None:
    character = chr(code_point)

    assert refused(entry_data(text=f"Texte {character}caché")) == {"text"}
    assert refused(with_nested("source", title=f"Titre {character}caché")) == {"source.title"}


@pytest.mark.parametrize("code_point", KEPT.values(), ids=KEPT.keys())
def test_line_breaks_tabs_and_french_non_breaking_spaces_are_kept(code_point: int) -> None:
    text = f"Première phrase{chr(code_point)}: suite."

    assert parse(entry_data(text=text)).text == text


def test_markup_is_kept_as_plain_text() -> None:
    # Never interpreted: the text is stored as is and escaped wherever it is shown.
    text = "<script>alert(1)</script> & <b>gras</b>"

    assert parse(entry_data(text=text)).text == text


# --- Published schema and robustness ---------------------------------------------------------


def test_the_published_json_schema_matches_the_models() -> None:
    # Regenerate with: cd backend && uv run paroles data schema > ../docs/schemas/statement-1.json
    assert SCHEMA_FILE.read_text(encoding="utf-8") == json_schema_text()


def test_the_json_schema_refuses_unknown_fields() -> None:
    schema = json.loads(json_schema_text())

    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "format",
        "person",
        "text",
        "language",
        "source",
        "attribution",
        "provenance",
    }


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=True) | st.text(),
    lambda children: st.lists(children, max_size=4) | st.dictionaries(st.text(), children),
    max_leaves=20,
)


@settings(max_examples=300)
@given(value=json_values)
def test_any_json_value_is_either_an_entry_or_a_validation_error(value: object) -> None:
    with contextlib.suppress(ValidationError):
        EntryV1.model_validate(value)


@settings(max_examples=300)
@given(
    section=st.sampled_from(["source", "person", "attribution", "provenance", "locator"]),
    key=st.text(max_size=12),
    value=json_values,
)
def test_any_change_to_a_valid_entry_is_either_valid_or_a_validation_error(
    section: str, key: str, value: object
) -> None:
    data = entry_data()
    data[section] = dict(data[section]) | {key: value}
    with contextlib.suppress(ValidationError):
        EntryV1.model_validate(data)


# S20-T4: an error names the rule and the field, never the value (it may come from a form of the
# site and be logged or answered: docs/03-architecture.md §3.5, ADR-0028).
@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        (None, "spoken_at", "2024-02-30"),
        ("source", "published_at", "2023-13"),
        ("source", "publisher_domain", "site_secret.example.org"),
        ("source", "url", "ftp://secret.example.org/x"),
        (None, "language", "Francais-secret"),
        ("person", "wikidata_qid", "Qsecret"),
    ],
)
def test_an_entry_error_never_repeats_the_value(
    section: str | None, field: str, value: str
) -> None:
    data = (
        entry_data(**{field: value}) if section is None else with_nested(section, **{field: value})
    )

    with pytest.raises(ValidationError) as refused:
        EntryV1.model_validate(data)

    assert value not in str(refused.value)
    assert [error["msg"] for error in refused.value.errors() if value in error["msg"]] == []
