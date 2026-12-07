# SPDX-License-Identifier: AGPL-3.0-or-later
"""Drop the stance judgments of a passage with the passage.

When the text of a statement or the segmentation rules change, the repository replaces its
passages (0011). A judgment labels the words of one passage: once they are gone, so is the
judgment, which the next search computes again on the new passage. Without this, `paroles
segment` stops at the first judged passage.

Revision ID: 0013
Revises: 0012
"""

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | None = None
depends_on: str | None = None

NAME = "fk_stance_judgment_passage_id_passage"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "stance_judgment", type_="foreignkey")
    op.create_foreign_key(
        op.f(NAME), "stance_judgment", "passage", ["passage_id"], ["id"], ondelete="CASCADE"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(NAME), "stance_judgment", type_="foreignkey")
    op.create_foreign_key(op.f(NAME), "stance_judgment", "passage", ["passage_id"], ["id"])
