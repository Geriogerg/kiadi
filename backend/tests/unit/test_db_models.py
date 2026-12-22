# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks on the ORM metadata that need no database."""

from enum import StrEnum

import pytest
from sqlalchemy import CheckConstraint
from sqlalchemy.dialects import postgresql

from paroles.adapters.db.models import Base, enum_columns
from paroles.adapters.db.types import EnumText
from paroles.domain import enums
from paroles.domain.enums import Attestation, StanceFlag, UserKind

DIALECT = postgresql.dialect()

# Tables of docs/03-architecture.md §3.4 (and §3.7), written out independently of the models.
DOCUMENTED_TABLES = {
    "person",
    "person_affiliation",
    "publisher",
    "source",
    "source_archive",
    "transcript",
    "transcript_segment",
    "speaker_attribution",
    "statement",
    "context_turn",
    "passage",
    "embedding_index",
    "topic",
    "topic_method",
    "passage_topic",
    "claim_query",
    "claim_stream_opening",
    "claim_summary",
    "stance_judgment",
    "stance_feedback",
    "stance_feedback_review",
    "llm_usage",
    "contribution",
    "verification_check",
    "contribution_evidence",
    "batch_sample",
    "app_user",
    "login_link",
    "user_session",
    "terms_acceptance",
    "retired_handle",
    "review_vote",
    "rater_factor",
    "contribution_score",
    "scoring_run",
    "reputation",
    "report",
    "moderation_action",
    "appeal",
    "right_of_reply",
    "ingestion_run",
    "raw_document",
    "pipeline_step",
    "revision",
    "audit_event",
}


def test_every_documented_table_has_a_model() -> None:
    assert set(Base.metadata.tables) == DOCUMENTED_TABLES


def test_enum_text_converts_both_ways_and_validates() -> None:
    column_type = EnumText(UserKind)

    assert column_type.process_bind_param(UserKind.BOT, DIALECT) == "bot"
    assert column_type.process_bind_param("bot", DIALECT) == "bot"
    assert column_type.process_bind_param(None, DIALECT) is None
    assert column_type.process_result_value("bot", DIALECT) is UserKind.BOT
    assert column_type.process_result_value(None, DIALECT) is None
    with pytest.raises(ValueError, match="superuser"):
        column_type.process_bind_param("superuser", DIALECT)


def _checks(table_name: str) -> dict[str, str]:
    table = Base.metadata.tables[table_name]
    return {
        # The naming convention may already have added the "ck_<table>_" prefix.
        str(constraint.name).removeprefix(f"ck_{table_name}_"): str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }


@pytest.mark.parametrize(("table", "column", "enum_cls"), enum_columns())
def test_every_enum_column_has_a_check_generated_from_its_enum(
    table: str, column: str, enum_cls: type[StrEnum]
) -> None:
    check = _checks(table)[f"{column}_enum"]

    assert check.startswith(f"{column} IN (")
    for member in enum_cls:
        assert f"'{member.value}'" in check


def test_every_domain_enum_is_stored_somewhere() -> None:
    used = {enum_cls for _, _, enum_cls in enum_columns()}
    defined = {
        value
        for value in vars(enums).values()
        if isinstance(value, type) and issubclass(value, StrEnum) and value is not StrEnum
    }

    # Stance flags and a moderator's attestations are stored as text arrays, with their own CHECK.
    assert defined - used == {StanceFlag, Attestation}
    assert all(f"'{flag.value}'" in _checks("stance_judgment")["flags_enum"] for flag in StanceFlag)
    attested = _checks("moderation_action")["attestations_enum"]
    assert all(f"'{attestation.value}'" in attested for attestation in Attestation)


def test_statement_keeps_the_direct_quote_check() -> None:
    assert _checks("statement")["is_direct_quote"] == "is_direct_quote"
