# SPDX-License-Identifier: AGPL-3.0-or-later
"""A request for a right of reply keeps the time it was decided (roadmap S15).

A closed request is kept 3 years after its decision (maintainer's decision of 2026-12-10,
docs/legal/retention.md), as a notice is: the purge needs that time, and a refusal kept none.

- ``decided_at`` is set when a request is published or refused, and only then (a CHECK);
- the requests already closed get one: the time of publication, or, for a refusal, the time
  the request was received (the earliest it can be: the purge never keeps one longer);
- an index on it serves the purge.

The application role keeps its rights on the table: a table-wide grant covers the new column.

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | None = None
depends_on: str | None = None

TABLE = "right_of_reply"
DECIDED = "ix_right_of_reply_decided_at"
CHECK = "ck_right_of_reply_decided_at_when_closed"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        f"UPDATE {TABLE} SET decided_at = CASE status"
        " WHEN 'published' THEN published_at WHEN 'refused' THEN received_at END"
        " WHERE status IN ('published', 'refused')"
    )
    op.create_check_constraint(
        op.f(CHECK), TABLE, "(status IN ('published', 'refused')) = (decided_at IS NOT NULL)"
    )
    op.create_index(op.f(DECIDED), TABLE, ["decided_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f(DECIDED), table_name=TABLE)
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.drop_column(TABLE, "decided_at")
