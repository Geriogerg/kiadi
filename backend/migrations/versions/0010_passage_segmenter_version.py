# SPDX-License-Identifier: AGPL-3.0-or-later
"""Name the segmentation rules of each passage.

Roadmap S06: passages are cut by versioned rules (paroles.domain.segmentation). The version lets
`paroles segment` find the passages of older rules and cut them again. No code wrote passages
before this step; any passage already there gets version '0' (unknown), so it is cut again.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("passage", sa.Column("segmenter_version", sa.Text(), nullable=True))
    op.execute("UPDATE passage SET segmenter_version = '0'")
    op.alter_column("passage", "segmenter_version", nullable=False)
    op.create_check_constraint(
        op.f("ck_passage_segmenter_version_not_empty"),
        "passage",
        "btrim(segmenter_version) <> ''",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_passage_segmenter_version_not_empty"), "passage", type_="check")
    op.drop_column("passage", "segmenter_version")
