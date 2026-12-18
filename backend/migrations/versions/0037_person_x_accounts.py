# SPDX-License-Identifier: AGPL-3.0-or-later
"""The accounts on X of a person (roadmap S21, ADR-0034 point 15).

- ``person.x_accounts``: the accounts a maintainer checked (``x_accounts`` in persons.yaml), the
  only ones that make a tweet the person's;
- ``person.x_accounts_wikidata``: Wikidata's (P2002, best rank, without an end time), without
  the ones the maintainer excluded (``x_accounts_excluded``); shown, never trusted.

Both written by ``paroles registry sync`` through the person's repository (a revision each time),
empty until then. The application role already reads and changes the table.

Revision ID: 0037
Revises: 0036
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    for column in ("x_accounts", "x_accounts_wikidata"):
        op.add_column(
            "person",
            sa.Column(
                column, postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
            ),
        )


def downgrade() -> None:
    for column in ("x_accounts_wikidata", "x_accounts"):
        op.drop_column("person", column)
