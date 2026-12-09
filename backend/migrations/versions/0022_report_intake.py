# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices of content to review: what the database refuses, and the client's count (roadmap S15).

``report`` exists since 0001 and is empty: nothing wrote it. Before ``POST /v1/reports`` does:

- a notice is a legal record, so the database itself refuses one without its explanation or
  without the good-faith declaration, and one that names anything but a statement or a passage
  (``target_type`` is now a domain enum);
- ``client_fingerprint_hash`` is all that is kept of the sender's network address (a keyed
  hash): the rate limit counts a client's recent notices by it, with its index.

The application role keeps its rights on the table (read, insert, update; no delete): a
table-wide grant covers the new column.

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | None = None
depends_on: str | None = None

CLIENT = "ix_report_client_fingerprint_hash_created_at"
EXPLANATION = "ck_report_explanation_not_empty"
GOOD_FAITH = "ck_report_good_faith_declared"
TARGET_TYPE = "ck_report_target_type_enum"


def upgrade() -> None:
    op.add_column("report", sa.Column("client_fingerprint_hash", sa.Text(), nullable=True))
    op.create_index(op.f(CLIENT), "report", ["client_fingerprint_hash", "created_at"], unique=False)
    op.create_check_constraint(op.f(EXPLANATION), "report", "btrim(explanation) <> ''")
    op.create_check_constraint(op.f(GOOD_FAITH), "report", "good_faith_declared")
    op.create_check_constraint(
        op.f(TARGET_TYPE), "report", "target_type IN ('statement', 'passage')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(TARGET_TYPE), "report", type_="check")
    op.drop_constraint(op.f(GOOD_FAITH), "report", type_="check")
    op.drop_constraint(op.f(EXPLANATION), "report", type_="check")
    op.drop_index(op.f(CLIENT), table_name="report")
    op.drop_column("report", "client_fingerprint_hash")
