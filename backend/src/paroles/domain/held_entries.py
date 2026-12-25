# SPDX-License-Identifier: AGPL-3.0-or-later
"""The entries of an import that wait for a moderator (roadmap S35b, ADR-0041). Pure, no I/O."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from paroles.domain.ids import ContributionId, SourceId, StatementId

# When an entry was read and by which version of its adapter: not what it says.
_READING = frozenset({"retrieved_at", "adapter_version"})


@dataclass(frozen=True, slots=True)
class HeldEntry:
    """An item of an import that waits for a moderator: its contribution, and the statement it
    would publish or correct, with its source."""

    contribution_id: ContributionId
    statement_id: StatementId
    source_id: SourceId


def _said(payload: Mapping[str, Any]) -> dict[str, Any]:
    provenance = {k: v for k, v in payload["provenance"].items() if k not in _READING}
    return {**payload, "provenance": provenance}


def same_entry(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two stored entries say the same, whenever each was read."""
    return _said(one) == _said(other)


def same_source(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two stored entries say the same of their source."""
    return bool(one["source"] == other["source"] and one["language"] == other["language"])
