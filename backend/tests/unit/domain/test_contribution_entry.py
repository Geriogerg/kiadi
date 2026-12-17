# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a contributor proposes, and the entry ``paroles.statement/1`` it becomes (roadmap S20,
ADR-0033). Fictional persons and invented words only."""

from datetime import UTC, date, datetime
from typing import Any

from paroles.domain.contribution_entry import (
    CONTRIBUTION_ADAPTER,
    MediaSpan,
    StatementProposal,
    proposal_entry,
)
from paroles.domain.entry_format import FORMAT_V1, EntryV1, Licence, PartialDate
from paroles.domain.enums import AttributionMethod, DatePrecision, SourceKind

QID = "Q123456789"
SUBMITTED = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
TEXT = "Ces mots sont inventés pour le test : il faut rouvrir la ligne de train du village."


def proposal(**changes: Any) -> StatementProposal:
    fields: dict[str, Any] = {
        "text": TEXT,
        "language": "fr",
        "source_url": "https://www.journal-exemple.fr/politique/article-42",
        "source_kind": SourceKind.PRESS_ARTICLE,
        "spoken_at": PartialDate(date(2026, 11, 1), DatePrecision.MONTH),
        "timestamp": None,
    }
    return StatementProposal(**(fields | changes))


def entry_of(proposed: StatementProposal, *, max_quote_chars: int = 3_000) -> EntryV1:
    return proposal_entry(
        proposed, wikidata_qid=QID, submitted_at=SUBMITTED, max_quote_chars=max_quote_chars
    )


# S20-T6: a contribution is stored as an entry of the one format every statement enters by; the
# pipeline then writes it as it writes an import (docs/11-format-entree.md).
def test_a_proposal_becomes_an_entry_of_the_format() -> None:
    entry = entry_of(proposal())

    assert entry.format == FORMAT_V1
    assert entry.person.wikidata_qid == QID
    assert entry.text == TEXT
    assert entry.language == "fr"
    assert entry.spoken_at == PartialDate(date(2026, 11, 1), DatePrecision.MONTH)
    assert entry.source.url == "https://www.journal-exemple.fr/politique/article-42"
    assert entry.source.kind is SourceKind.PRESS_ARTICLE
    # A short quotation: the source keeps its rights. The trust of a publisher comes from the
    # registry when the contribution is decided, never from the contributor.
    assert entry.source.license is Licence.ALL_RIGHTS_RESERVED
    assert entry.source.publisher_domain is None
    assert entry.source.title is None
    assert entry.locator is None
    assert entry.attribution.method is AttributionMethod.MANUAL
    assert entry.provenance.adapter == CONTRIBUTION_ADAPTER
    assert entry.provenance.adapter_version == "1"
    assert entry.provenance.retrieved_at == SUBMITTED
    assert entry.provenance.source_record_id is None
    # What is stored reads back as the same entry.
    assert EntryV1.model_validate(entry.to_json_dict()) == entry


def test_a_moment_of_a_video_becomes_the_locator_of_its_entry() -> None:
    entry = entry_of(
        proposal(
            source_url="https://video.exemple.fr/emission/12",
            source_kind=SourceKind.VIDEO,
            timestamp=MediaSpan(start_ms=61_000, end_ms=75_500),
        )
    )

    assert entry.locator is not None
    assert (entry.locator.start_ms, entry.locator.end_ms) == (61_000, 75_500)
    assert (entry.locator.char_start, entry.locator.char_end) == (None, None)


def test_the_date_of_the_words_is_optional() -> None:
    assert entry_of(proposal(spoken_at=None)).spoken_at is None
