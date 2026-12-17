# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a contributor proposes, and the entry ``paroles.statement/1`` it becomes (roadmap S20,
ADR-0033). Pure functions, no I/O.

A contribution is stored as an entry of the one format every statement enters by
(docs/11-format-entree.md): the pipeline then writes it as it writes an import. The contributor
names the person, the words, their language and source; the rest is fixed here, never chosen:
a short quotation keeps the rights of its source (``all-rights-reserved``), the attribution is
the contributor's (``manual``), and the trust of a publisher comes from the registry when the
contribution is decided.
"""

from dataclasses import dataclass
from datetime import datetime

from paroles.domain.entry_format import FORMAT_V1, EntryV1, Licence, PartialDate
from paroles.domain.enums import AttributionMethod, SourceKind

CONTRIBUTION_ADAPTER = "contribution"  # provenance.adapter of every contributed entry
PAYLOAD_VERSION = 1  # the version of what a contributor proposes; stored with the contribution


@dataclass(frozen=True, slots=True)
class MediaSpan:
    """Where the words are in an audio or a video, in milliseconds from its start."""

    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class StatementProposal:
    """The words of one person in one source, as a contributor proposes them."""

    text: str
    language: str
    source_url: str
    source_kind: SourceKind
    spoken_at: PartialDate | None = None
    timestamp: MediaSpan | None = None


def proposal_entry(
    proposal: StatementProposal,
    *,
    wikidata_qid: str,
    submitted_at: datetime,
    max_quote_chars: int,
) -> EntryV1:
    """The entry a proposal becomes."""
    span = proposal.timestamp
    data: dict[str, object] = {
        "format": FORMAT_V1,
        "person": {"wikidata_qid": wikidata_qid},
        "text": proposal.text,
        "language": proposal.language,
        "spoken_at": None if proposal.spoken_at is None else proposal.spoken_at.written(),
        "source": {
            "url": proposal.source_url,
            "kind": proposal.source_kind.value,
            "license": Licence.ALL_RIGHTS_RESERVED.value,
        },
        "locator": None if span is None else {"start_ms": span.start_ms, "end_ms": span.end_ms},
        "attribution": {"method": AttributionMethod.MANUAL.value},
        "provenance": {
            "adapter": CONTRIBUTION_ADAPTER,
            "adapter_version": str(PAYLOAD_VERSION),
            "retrieved_at": submitted_at.isoformat(),
        },
    }
    present = {key: value for key, value in data.items() if value is not None}
    return EntryV1.model_validate(present, context={"max_text_chars": max_quote_chars})
