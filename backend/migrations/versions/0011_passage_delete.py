# SPDX-License-Identifier: AGPL-3.0-or-later
"""Let the application role replace the passages of a statement.

``passage`` is derived from the statement's text by versioned rules (roadmap S06): when the text
of a statement or the segmentation rules change, the repository replaces its passages, which
needs DELETE on this one table. The statement and its history stay as they are.

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON passage TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON passage FROM {ROLE}")
