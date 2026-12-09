# SPDX-License-Identifier: AGPL-3.0-or-later
"""Let the application role drop the stance labels of a passage cut again.

Since roadmap R13 a new cut of a statement keeps the ID of each passage whose text is unchanged,
so that the gold labels of the evaluation set and the vectors outlive a correction elsewhere in
the statement. Its stance labels were read with neighbours that may have changed: the repository
drops them, which needs DELETE on this one table (the passages it removes still drop theirs by
cascade, migration 0013).

Revision ID: 0017
Revises: 0016
"""

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON stance_judgment TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON stance_judgment FROM {ROLE}")
