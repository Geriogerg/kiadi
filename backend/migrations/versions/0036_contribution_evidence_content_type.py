# SPDX-License-Identifier: AGPL-3.0-or-later
"""The content type of the copy a contribution is held on (roadmap S21, ADR-0034 point 8).

``contribution_evidence.content_type``: the Content-Type of a page as received, which names its
charset (``application/json`` for the answer of oEmbed), so that a moderator's tool (S25) decodes
the kept copy as the worker did. At most 255 characters; null for a copy kept before this
migration (read as UTF-8, as a page without a charset is).

Revision ID: 0036
Revises: 0035
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | None = None
depends_on: str | None = None

LENGTH = "ck_contribution_evidence_content_type_length"


def upgrade() -> None:
    op.add_column("contribution_evidence", sa.Column("content_type", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f(LENGTH),
        "contribution_evidence",
        "content_type IS NULL OR char_length(content_type) BETWEEN 1 AND 255",
    )


def downgrade() -> None:
    op.drop_constraint(op.f(LENGTH), "contribution_evidence", type_="check")
    op.drop_column("contribution_evidence", "content_type")
