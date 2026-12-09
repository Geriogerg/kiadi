# SPDX-License-Identifier: AGPL-3.0-or-later
"""A notice keeps the statement it was received about (roadmap S15).

A reader reports a statement or one of its passages (``target_type``, ``target_id``: what was
named). A passage is replaced when its source corrects its words (a new cut gives new IDs):
the notice then named nothing, and a moderator could neither read which statement it was
about nor close it with a decision.

``report.statement_id`` is that statement, found when the notice is received. It is empty for
the notices recorded before: their statement is still looked up from what they name.

The application role keeps its rights on the table (read, insert, update; no delete): a
table-wide grant covers the new column.

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | None = None
depends_on: str | None = None

STATEMENT = "fk_report_statement_id_statement"
INDEX = "ix_report_statement_id"


def upgrade() -> None:
    op.add_column("report", sa.Column("statement_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f(STATEMENT), "report", "statement", ["statement_id"], ["id"])
    op.create_index(op.f(INDEX), "report", ["statement_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f(INDEX), table_name="report")
    op.drop_constraint(op.f(STATEMENT), "report", type_="foreignkey")
    op.drop_column("report", "statement_id")
