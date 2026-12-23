# SPDX-License-Identifier: AGPL-3.0-or-later
"""Example adapter, to copy for a new source (S37b, route A of ADR-0031).

Its source is invented: an "Assemblée d'Exemple" that would publish its debates as a CSV table,
one row per statement, under the Licence Ouverte, at ``exemple.example`` (a domain reserved for
examples). Only the tests and the fixture of ``tests/fixtures/exemple/`` use it. How to propose
an adapter, and the checklist its review follows: ``docs/11-format-entree.md`` §11.10.

What every adapter keeps, whatever its source:

- it reads a file the maintainer downloaded and returns entries of ``paroles.statement/1``; it
  never writes to the database (an import-linter contract forbids it) and calls no service:
  ``paroles import`` validates and writes what it returns, under the source's bot account;
- it finds the speaker by an identifier the source gives (here the Wikidata QID; for
  ``an-syceron``, the Assemblée's ``id_acteur``), never by a name alone; then it checks the name
  the source gives against the person's attribution names (``is_named``): a name that is not
  theirs gives no entry, since the identifier is wrong somewhere;
- it keeps the words as the source gives them (only the spaces around a cell go): no correction,
  no translation, no paraphrase;
- it states no date, title or moment the source does not state;
- whatever it leaves out is counted in its report, which its command prints;
- its name and version are in every entry (``provenance``): a change of what it writes is a new
  version.
"""

import csv
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from paroles.domain.entry_format import FORMAT_V1, EntryV1
from paroles.domain.errors import SourceReadError

ADAPTER = "exemple"
ADAPTER_VERSION = "1"
PUBLISHER_DOMAIN = "exemple.example"
LICENCE = "etalab-2.0"
# The columns of the table, in the source's own words: the sitting, the statement, the day of the
# sitting, the speaker's Wikidata QID and name, the words, and the page of the record.
COLUMNS = ("seance", "intervention", "date", "qid", "orateur", "texte", "url")


@dataclass(slots=True)
class ExempleReport:
    rows: int = 0
    entries_by_person: Counter[str] = field(default_factory=Counter)
    # QIDs of speakers who are not active persons of the registry: rows left out.
    unknown_speakers: Counter[str] = field(default_factory=Counter)
    # (QID, the source's name): rows left out, the name not one of the person's.
    name_mismatches: Counter[tuple[str, str]] = field(default_factory=Counter)
    empty_texts: int = 0
    # Lines of the rows whose values make no valid entry (a date, an address…).
    invalid_rows: list[int] = field(default_factory=list)


class Speaker(Protocol):
    """A person of the registry, as the adapter reads it (``paroles.domain.entities.Person``)."""

    @property
    def wikidata_qid(self) -> str | None: ...

    def is_named(self, label: str) -> bool: ...


class ExempleAdapter:
    def __init__(self, speakers: Mapping[str, Speaker], *, retrieved_at: datetime) -> None:
        """``speakers``: the active persons the source may name, by Wikidata QID."""
        self._speakers = speakers
        self._retrieved_at = retrieved_at
        self.report = ExempleReport()

    @staticmethod
    def speaker_qids(path: Path) -> set[str]:
        """The QIDs the table names: the persons its command reads from the registry."""
        return {row["qid"].strip() for _, row in _rows(path)}

    def entries(self, path: Path) -> Iterator[EntryV1]:
        """The entries of the table, in its order; what is left out goes to the report."""
        for line, row in _rows(path):
            self.report.rows += 1
            entry = self._entry(line, row)
            if entry is not None:
                yield entry

    def _entry(self, line: int, row: Mapping[str, str]) -> EntryV1 | None:
        qid = row["qid"].strip()
        speaker = self._speakers.get(qid)
        if speaker is None:
            self.report.unknown_speakers[qid] += 1
            return None
        name = row["orateur"].strip()
        if not speaker.is_named(name):
            self.report.name_mismatches[(qid, name)] += 1
            return None
        text = row["texte"].strip()
        if not text:
            self.report.empty_texts += 1
            return None
        try:
            entry = EntryV1.model_validate(
                {
                    "format": FORMAT_V1,
                    "person": {"wikidata_qid": qid},
                    "text": text,
                    "language": "fr",
                    "spoken_at": row["date"].strip(),
                    "source": {
                        "url": row["url"].strip(),
                        "kind": "parliament_record",
                        "external_id": row["seance"].strip(),
                        "publisher_domain": PUBLISHER_DOMAIN,
                        "license": LICENCE,
                    },
                    "attribution": {"method": "metadata", "evidence": f"qid={qid}"},
                    "provenance": {
                        "adapter": ADAPTER,
                        "adapter_version": ADAPTER_VERSION,
                        "source_record_id": row["intervention"].strip(),
                        "retrieved_at": self._retrieved_at,
                    },
                }
            )
        except ValidationError:
            self.report.invalid_rows.append(line)
            return None
        self.report.entries_by_person[qid] += 1
        return entry


def _rows(path: Path) -> Iterator[tuple[int, dict[str, str]]]:
    """Each row of the table with the line it ends on; the header names every column."""
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            missing = [column for column in COLUMNS if column not in (reader.fieldnames or ())]
            if missing:
                raise SourceReadError(f"the table lacks the columns {', '.join(missing)}")
            for row in reader:
                # A short row leaves its last cells empty (None): read as empty text.
                yield reader.line_num, {column: row[column] or "" for column in COLUMNS}
    except UnicodeDecodeError:
        raise SourceReadError("the table is not UTF-8 text") from None
    except csv.Error as exc:
        raise SourceReadError(f"the table is not CSV: {exc}") from None
