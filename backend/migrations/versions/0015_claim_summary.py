# SPDX-License-Identifier: AGPL-3.0-or-later
"""Claim searches: their filters, their passages, their summaries (roadmap S11, ADR-0010).

- ``claim_query`` records the filters of a search and the passages it found, best first, so a
  share link shows the same passages later; an index on (client fingerprint, time) serves the
  rate limit, which counts a client's recent searches.
- ``claim_summary`` holds the summary of one search, with the passages given to the writer and
  the exact system that wrote it. It is deleted with its search (``ON DELETE CASCADE``): the
  retention of a summary is its search's (docs/legal/retention.md). The application role may
  only add and read summaries.
- ``llm_usage.purpose`` takes ``summary``: the summary's cost counts in the monthly budget.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
PURPOSE = "ck_llm_usage_purpose_enum"


def upgrade() -> None:
    op.add_column(
        "claim_query",
        sa.Column(
            "filters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "claim_query",
        sa.Column(
            "passage_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_claim_query_client_fingerprint_hash_created_at",
        "claim_query",
        ["client_fingerprint_hash", "created_at"],
        unique=False,
    )
    op.create_table(
        "claim_summary",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("claim_query_id", sa.Uuid(), nullable=False),
        sa.Column("sentences", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("passage_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("summary_key", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(engine) <> ''", name=op.f("ck_claim_summary_engine_not_empty")),
        sa.CheckConstraint(
            "btrim(engine_version) <> ''", name=op.f("ck_claim_summary_engine_version_not_empty")
        ),
        sa.CheckConstraint(
            "btrim(prompt_version) <> ''", name=op.f("ck_claim_summary_prompt_version_not_empty")
        ),
        sa.CheckConstraint(
            "btrim(summary_key) <> ''", name=op.f("ck_claim_summary_summary_key_not_empty")
        ),
        sa.ForeignKeyConstraint(
            ["claim_query_id"],
            ["claim_query.id"],
            name=op.f("fk_claim_summary_claim_query_id_claim_query"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_summary")),
        sa.UniqueConstraint("claim_query_id", name=op.f("uq_claim_summary_claim_query_id")),
    )
    op.create_index(
        op.f("ix_claim_summary_summary_key"), "claim_summary", ["summary_key"], unique=False
    )
    op.execute(f"GRANT SELECT, INSERT ON claim_summary TO {ROLE}")
    op.drop_constraint(op.f(PURPOSE), "llm_usage", type_="check")
    op.create_check_constraint(op.f(PURPOSE), "llm_usage", "purpose IN ('stance', 'summary')")


def downgrade() -> None:
    # The ledger is never rewritten: with summary rows in it, restoring the check fails.
    op.drop_constraint(op.f(PURPOSE), "llm_usage", type_="check")
    op.create_check_constraint(op.f(PURPOSE), "llm_usage", "purpose IN ('stance')")
    op.execute(f"REVOKE ALL ON claim_summary FROM {ROLE}")
    op.drop_index(op.f("ix_claim_summary_summary_key"), table_name="claim_summary")
    op.drop_table("claim_summary")
    op.drop_index("ix_claim_query_client_fingerprint_hash_created_at", table_name="claim_query")
    op.drop_column("claim_query", "passage_ids")
    op.drop_column("claim_query", "filters")
