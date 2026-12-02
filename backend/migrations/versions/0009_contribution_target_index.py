# SPDX-License-Identifier: AGPL-3.0-or-later
"""Index the target of a contribution.

The import looks up the corrections waiting for review on a statement, and the export the last
published correction of each statement (S03): both filter on (target_type, target_id), which had
no index. Partial: most contributions add something and have no target.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_index(
        "ix_contribution_target_type_target_id",
        "contribution",
        ["target_type", "target_id"],
        postgresql_where=sa.text("target_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_contribution_target_type_target_id", table_name="contribution")
