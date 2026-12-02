# SPDX-License-Identifier: AGPL-3.0-or-later
"""Store how much of an affiliation date is known (day, month or year).

Wikidata returns a date known only to the year as 1 January of that year. Without the
precision, that day would be shown as if somebody had stated it. From now on a date is never
stored without its precision.

Rows that already exist were imported before the precision was read, and the cached responses
of that time do not hold it. They get the coarsest precision, ``year``: nothing more precise
than what is certain can then be shown. The next ``paroles registry sync`` reads the real
precision from Wikidata and corrects them, through a revision of the person like any change.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

TABLE = "person_affiliation"
PRECISIONS = "'day', 'month', 'year'"


def upgrade() -> None:
    for name in ("start", "end"):
        op.add_column(TABLE, sa.Column(f"{name}_precision", sa.Text(), nullable=True))
        op.execute(f"UPDATE {TABLE} SET {name}_precision = 'year' WHERE {name}_date IS NOT NULL")
        op.create_check_constraint(
            op.f(f"ck_{TABLE}_{name}_precision_enum"), TABLE, f"{name}_precision IN ({PRECISIONS})"
        )
        op.create_check_constraint(
            op.f(f"ck_{TABLE}_{name}_precision_with_date"),
            TABLE,
            f"({name}_date IS NULL) = ({name}_precision IS NULL)",
        )


def downgrade() -> None:
    for name in ("start", "end"):
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}_precision_with_date"), TABLE, type_="check")
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}_precision_enum"), TABLE, type_="check")
        op.drop_column(TABLE, f"{name}_precision")
