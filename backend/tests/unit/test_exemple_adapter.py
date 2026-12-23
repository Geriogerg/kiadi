# SPDX-License-Identifier: AGPL-3.0-or-later
"""The example adapter (S37b, route A of ADR-0031): a model to copy for a new source.

Its source is invented (the debates of an "Assemblée d'Exemple", as a CSV table): fictional
speakers and invented text only.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from paroles.adapters.sources.exemple import ExempleAdapter
from paroles.domain.entities import Person
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import DataLayer, PersonKind
from paroles.domain.errors import SourceReadError
from paroles.domain.ids import PersonId, uuid7

RETRIEVED = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
HEADER = "seance,intervention,date,qid,orateur,texte,url\n"
URL = "https://exemple.example/debats/S-2026-001"


def registered(qid: str, name: str) -> Person:
    return Person(
        id=PersonId(uuid7()),
        display_name=name,
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=qid,
    )


SPEAKERS = {
    "Q100000001": registered("Q100000001", "Alice Exemple"),
    "Q100000002": registered("Q100000002", "Bruno Exemple"),
}


def table(tmp_path: Path, *rows: str, header: str = HEADER) -> Path:
    path = tmp_path / "debats.csv"
    path.write_text(header + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


def adapted(path: Path) -> tuple[ExempleAdapter, list[EntryV1]]:
    adapter = ExempleAdapter(SPEAKERS, retrieved_at=RETRIEVED)
    return adapter, list(adapter.entries(path))


def test_a_row_of_a_known_speaker_becomes_one_entry(tmp_path: Path) -> None:
    # Two paragraphs in one quoted cell, a non-breaking space before "?": the words stay as the
    # source gives them; only the spaces around the cell go.
    path = table(
        tmp_path,
        f'S-2026-001,I-7,2026-03-12,Q100000001,Mme Alice Exemple,"  Première phrase inventée.\n'
        f'Seconde phrase inventée\u00a0? ",{URL}',
    )

    adapter, entries = adapted(path)

    assert entries == [
        EntryV1.model_validate(
            {
                "format": "paroles.statement/1",
                "person": {"wikidata_qid": "Q100000001"},
                "text": "Première phrase inventée.\nSeconde phrase inventée\u00a0?",
                "language": "fr",
                "spoken_at": "2026-03-12",
                "source": {
                    "url": URL,
                    "kind": "parliament_record",
                    "external_id": "S-2026-001",
                    "publisher_domain": "exemple.example",
                    "license": "etalab-2.0",
                },
                "attribution": {"method": "metadata", "evidence": "qid=Q100000001"},
                "provenance": {
                    "adapter": "exemple",
                    "adapter_version": "1",
                    "source_record_id": "I-7",
                    "retrieved_at": "2026-12-23T09:00:00+00:00",
                },
            }
        )
    ]
    assert adapter.report.rows == 1
    assert adapter.report.entries_by_person == {"Q100000001": 1}


def test_a_speaker_not_in_the_registry_gives_no_entry_and_is_counted(tmp_path: Path) -> None:
    path = table(
        tmp_path,
        f"S-2026-001,I-8,2026-03-12,Q100000009,M. Denis Horsregistre,Texte inventé.,{URL}",
    )

    adapter, entries = adapted(path)

    assert entries == []
    assert adapter.report.unknown_speakers == {"Q100000009": 1}


def test_a_speaker_named_otherwise_gives_no_entry_and_is_counted(tmp_path: Path) -> None:
    # The QID is Bruno's, the source names someone else: an error somewhere, never a guess.
    path = table(
        tmp_path,
        f"S-2026-001,I-9,2026-03-12,Q100000002,Mme Chloé Autre,Texte inventé.,{URL}",
        f"S-2026-001,I-10,2026-03-12,Q100000002,M. Bruno Exemple,Texte inventé.,{URL}",
    )

    adapter, entries = adapted(path)

    assert [entry.provenance.source_record_id for entry in entries] == ["I-10"]
    assert adapter.report.name_mismatches == {("Q100000002", "Mme Chloé Autre"): 1}


def test_an_empty_text_gives_no_entry_and_is_counted(tmp_path: Path) -> None:
    path = table(tmp_path, f'S-2026-001,I-11,2026-03-12,Q100000001,Mme Alice Exemple,"  ",{URL}')

    adapter, entries = adapted(path)

    assert entries == []
    assert adapter.report.empty_texts == 1


def test_a_row_that_makes_no_valid_entry_is_counted_with_its_line(tmp_path: Path) -> None:
    path = table(
        tmp_path,
        f"S-2026-001,I-12,2026-03-12,Q100000001,Mme Alice Exemple,Texte inventé.,{URL}",
        f"S-2026-001,I-13,2026-13-45,Q100000001,Mme Alice Exemple,Texte inventé.,{URL}",
        "S-2026-001,I-14,2026-03-12,Q100000001,Mme Alice Exemple,Texte inventé.,pas-une-adresse",
    )

    adapter, entries = adapted(path)

    assert [entry.provenance.source_record_id for entry in entries] == ["I-12"]
    assert adapter.report.invalid_rows == [3, 4]  # lines of the file, the header being line 1


@pytest.mark.parametrize(
    ("header", "said"),
    [
        ("seance,intervention,date,qid,orateur\n", "texte, url"),
        ("seance;intervention;date;qid;orateur;texte;url\n", "seance, intervention"),
    ],
)
def test_a_file_without_the_expected_columns_is_refused(
    tmp_path: Path, header: str, said: str
) -> None:
    path = table(tmp_path, header=header)

    with pytest.raises(SourceReadError, match=f"lacks the columns {said}"):
        adapted(path)


def test_a_file_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "debats.csv"
    path.write_bytes(HEADER.encode() + "S,I,2026-03-12,Q1,Mme Élise,Texte,u\n".encode("latin-1"))

    with pytest.raises(SourceReadError, match="UTF-8"):
        adapted(path)


def test_a_cell_the_csv_reader_cannot_read_is_refused(tmp_path: Path) -> None:
    # Beyond the reader's limit of a cell (131 072 characters): an error of the file, not a row.
    path = table(tmp_path, f"S,I,2026-03-12,Q100000001,Mme Alice Exemple,{'x' * 140_000},{URL}")

    with pytest.raises(SourceReadError, match="not CSV"):
        adapted(path)
