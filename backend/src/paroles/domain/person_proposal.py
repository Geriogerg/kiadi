# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person proposed by a contributor (roadmap S24, ADR-0035). Pure, no I/O.

A contributor who cannot find a person on the site proposes them: their name, why they are a
public figure, a public page that shows it, and their Wikidata ID when the contributor knows
it. The proposal is kept as an ``add_person`` contribution: nothing is written about the
person before a moderator accepts them (S25), so a private individual never appears anywhere.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from paroles.domain.contribution_entry import public_page
from paroles.domain.entry_format import remove_hidden
from paroles.domain.errors import ProposalRefusal, ProposalRefusedError

PERSON_PROPOSAL_VERSION = 1  # the version of the payload of an add_person contribution
NAME_MAX_CHARS = 200
ROLE_MAX_CHARS = 500
_QID = re.compile(r"Q[1-9][0-9]*")

_EMPTY = "this field is required"
_TOO_LONG = "this field is longer than {limit} characters"
_HIDDEN = "this field contains a hidden or control character"
_NOT_A_QID = "a Wikidata ID is written Q followed by its number, as Q42"


@dataclass(frozen=True, slots=True)
class PersonProposal:
    """Who a contributor proposes, and why they are a public figure."""

    name: str
    public_role: str  # why they are a public figure: their office, their work
    source_url: str  # a public page that shows it
    wikidata_qid: str | None = None

    def payload(self) -> dict[str, Any]:
        """The payload of the contribution that keeps it."""
        return {
            "name": self.name,
            "public_role": self.public_role,
            "source": {"url": self.source_url},
            "wikidata_qid": self.wikidata_qid,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "PersonProposal":
        """The proposal a contribution keeps."""
        return cls(
            name=payload["name"],
            public_role=payload["public_role"],
            source_url=payload["source"]["url"],
            wikidata_qid=payload["wikidata_qid"],
        )


def _text(value: str, field: str, limit: int) -> str:
    """One line of text: its spaces reduced, in NFC, without hidden characters."""
    tidy = " ".join(unicodedata.normalize("NFC", value).split())
    if remove_hidden(tidy) != tidy:
        raise ProposalRefusedError((field,), _HIDDEN, ProposalRefusal.HIDDEN_CHARACTER)
    if not tidy:
        raise ProposalRefusedError((field,), _EMPTY, ProposalRefusal.EMPTY)
    if len(tidy) > limit:
        raise ProposalRefusedError(
            (field,), _TOO_LONG.format(limit=limit), ProposalRefusal.TOO_LONG
        )
    return tidy


def _qid(value: str | None) -> str | None:
    tidy = None if value is None else value.strip()
    if not tidy:
        return None
    if not _QID.fullmatch(tidy):
        raise ProposalRefusedError(("wikidata_qid",), _NOT_A_QID, ProposalRefusal.MALFORMED)
    return tidy


def checked_person_proposal(proposal: PersonProposal) -> PersonProposal:
    """The proposal as it is kept.

    Raises:
        ProposalRefusedError: If it breaks a rule; its field says where. The message never
            holds what was sent.
    """
    return PersonProposal(
        name=_text(proposal.name, "name", NAME_MAX_CHARS),
        public_role=_text(proposal.public_role, "public_role", ROLE_MAX_CHARS),
        source_url=public_page(proposal.source_url),
        wikidata_qid=_qid(proposal.wikidata_qid),
    )
