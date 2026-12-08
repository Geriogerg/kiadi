# SPDX-License-Identifier: AGPL-3.0-or-later
"""The openings of a search's stream (roadmap R07, review M-09).

- ``claim_stream_opening`` records each opening of a stream while passages were left to
  classify, with the keyed hash of the client that opened it. The rate limit counts every one
  but the first of its search (the smallest id), so a stream opened again and again costs the
  client a search each time. An index on (client fingerprint, time) serves the count.
- Deleted with its search (``ON DELETE CASCADE``): its retention is its search's
  (docs/legal/retention.md). The application role may only add and read openings.

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.create_table(
        "claim_stream_opening",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("claim_query_id", sa.Uuid(), nullable=False),
        sa.Column("client_fingerprint_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "btrim(client_fingerprint_hash) <> ''",
            name=op.f("ck_claim_stream_opening_client_fingerprint_hash_not_empty"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_query_id"],
            ["claim_query.id"],
            name=op.f("fk_claim_stream_opening_claim_query_id_claim_query"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_stream_opening")),
    )
    op.create_index(
        op.f("ix_claim_stream_opening_claim_query_id"),
        "claim_stream_opening",
        ["claim_query_id"],
        unique=False,
    )
    op.create_index(
        "ix_claim_stream_opening_client_fingerprint_hash_created_at",
        "claim_stream_opening",
        ["client_fingerprint_hash", "created_at"],
        unique=False,
    )
    op.execute(f"GRANT SELECT, INSERT ON claim_stream_opening TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE ALL ON claim_stream_opening FROM {ROLE}")
    op.drop_index(
        "ix_claim_stream_opening_client_fingerprint_hash_created_at",
        table_name="claim_stream_opening",
    )
    op.drop_index(op.f("ix_claim_stream_opening_claim_query_id"), table_name="claim_stream_opening")
    op.drop_table("claim_stream_opening")
