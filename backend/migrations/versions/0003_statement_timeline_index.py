# SPDX-License-Identifier: AGPL-3.0-or-later
"""Timeline index in the order the timeline query asks for.

A person's public statements are listed by `spoken_at DESC NULLS LAST, id DESC`. The index of
migration 0001 used PostgreSQL's default order for DESC (NULLS FIRST) and an ascending id, so
the planner had to sort every statement of the person before applying LIMIT.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None

INDEX = "ix_statement_person_id_spoken_at"


def upgrade() -> None:
    op.drop_index(INDEX, table_name="statement")
    op.create_index(
        INDEX,
        "statement",
        ["person_id", sa.literal_column("spoken_at DESC NULLS LAST"), sa.literal_column("id DESC")],
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="statement")
    op.create_index(INDEX, "statement", ["person_id", sa.literal_column("spoken_at DESC"), "id"])
