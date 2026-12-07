# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ledger of paid LLM calls, which the monthly budget sums (roadmap S10, ADR-0017).

One row per classification sent to a provider: tokens, cost in euros, attempts and outcome, with
the engine, model and prompt versions. No hypothesis and no passage text. The application role
may only add and read rows: the spending it is held to cannot be rewritten.

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.create_table(
        "llm_usage",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("cost_eur", sa.Numeric(precision=12, scale=8), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.CheckConstraint("btrim(engine) <> ''", name=op.f("ck_llm_usage_engine_not_empty")),
        sa.CheckConstraint(
            "btrim(engine_version) <> ''", name=op.f("ck_llm_usage_engine_version_not_empty")
        ),
        sa.CheckConstraint(
            "btrim(prompt_version) <> ''", name=op.f("ck_llm_usage_prompt_version_not_empty")
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND attempts >= 0 AND cost_eur >= 0",
            name=op.f("ck_llm_usage_non_negative"),
        ),
        sa.CheckConstraint("purpose IN ('stance')", name=op.f("ck_llm_usage_purpose_enum")),
        sa.CheckConstraint(
            "outcome IN ('ok', 'invalid_output', 'failed')", name=op.f("ck_llm_usage_outcome_enum")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_usage")),
    )
    op.create_index(op.f("ix_llm_usage_created_at"), "llm_usage", ["created_at"], unique=False)
    op.execute(f"GRANT SELECT, INSERT ON llm_usage TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE ALL ON llm_usage FROM {ROLE}")
    op.drop_index(op.f("ix_llm_usage_created_at"), table_name="llm_usage")
    op.drop_table("llm_usage")
