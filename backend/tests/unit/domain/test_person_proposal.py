# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person proposed by a contributor (roadmap S24, ADR-0035): who they are, why they are a
public figure and a public page that shows it, and their Wikidata ID when the contributor knows
it. Nothing is written about a person before a moderator accepts them (S25). Fictional persons
only."""

from typing import Any

import pytest

from paroles.domain.errors import ProposalRefusal, ProposalRefusedError
from paroles.domain.person_proposal import (
    PERSON_PROPOSAL_VERSION,
    PersonProposal,
    checked_person_proposal,
)

_R = ProposalRefusal
PAGE = "https://www.mairie-exemple.fr/le-conseil/la-maire"


def proposed(**changes: Any) -> PersonProposal:
    fields: dict[str, Any] = {
        "name": "  Paule   Exemple ",
        "public_role": "Maire de Village-Exemple depuis 2020.",
        "source_url": PAGE + "?utm_source=partage#haut",
        "wikidata_qid": " Q123456789 ",
    }
    return PersonProposal(**(fields | changes))


def test_a_proposal_is_kept_tidy_and_becomes_its_payload() -> None:
    kept = checked_person_proposal(proposed())

    assert kept == PersonProposal(
        name="Paule Exemple",
        public_role="Maire de Village-Exemple depuis 2020.",
        source_url=PAGE,
        wikidata_qid="Q123456789",
    )
    assert kept.payload() == {
        "name": "Paule Exemple",
        "public_role": "Maire de Village-Exemple depuis 2020.",
        "source": {"url": PAGE},
        "wikidata_qid": "Q123456789",
    }
    assert PersonProposal.from_payload(kept.payload()) == kept
    assert PERSON_PROPOSAL_VERSION == 1


def test_the_wikidata_id_is_optional() -> None:
    kept = checked_person_proposal(proposed(wikidata_qid=None))

    assert kept.wikidata_qid is None
    assert kept.payload()["wikidata_qid"] is None
    assert checked_person_proposal(proposed(wikidata_qid="  ")).wikidata_qid is None


@pytest.mark.parametrize(
    ("changes", "field", "reason"),
    [
        pytest.param({"name": "   "}, ("name",), _R.EMPTY, id="no-name"),
        pytest.param({"name": "P" * 201}, ("name",), _R.TOO_LONG, id="long-name"),
        pytest.param(
            {"name": "Paule" + chr(0x200B) + "Exemple"},
            ("name",),
            _R.HIDDEN_CHARACTER,
            id="hidden-in-name",
        ),
        pytest.param({"public_role": ""}, ("public_role",), _R.EMPTY, id="no-role"),
        pytest.param({"public_role": "r" * 501}, ("public_role",), _R.TOO_LONG, id="long-role"),
        pytest.param(
            {"source_url": "http://10.0.0.1/maire"}, ("source", "url"), _R.NOT_PUBLIC, id="private"
        ),
        pytest.param({"source_url": ""}, ("source", "url"), _R.NOT_A_PAGE, id="no-page"),
        pytest.param({"wikidata_qid": "Q0"}, ("wikidata_qid",), _R.MALFORMED, id="qid-zero"),
        pytest.param(
            {"wikidata_qid": "https://www.wikidata.org/wiki/Q42"},
            ("wikidata_qid",),
            _R.MALFORMED,
            id="qid-as-a-link",
        ),
    ],
)
def test_a_proposal_that_breaks_a_rule_is_refused_on_its_field(
    changes: dict[str, Any], field: tuple[str, ...], reason: ProposalRefusal
) -> None:
    with pytest.raises(ProposalRefusedError) as refused:
        checked_person_proposal(proposed(**changes))

    assert (refused.value.field, refused.value.reason) == (field, reason)
    for value in changes.values():
        if value.strip():
            assert value not in str(refused.value)
