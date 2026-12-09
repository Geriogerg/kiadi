# SPDX-License-Identifier: AGPL-3.0-or-later
"""Drop topic labels with their passage, and feedback with its stance label (roadmap R16, m-01).

Both are derived data, like ``stance_judgment`` since 0013. A topic label (S14) names the words
of one passage: when a new cut removes the passage, the label goes. Feedback is about one stance
label: when the label goes (its passage removed, or its neighbours changed, R13), so does the
feedback. Without these, cutting a statement again stops at the first tagged passage or at the
first label that received feedback.

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | None = None
depends_on: str | None = None

# (constraint, table, column, referred table)
_KEYS = (
    ("fk_passage_topic_passage_id_passage", "passage_topic", "passage_id", "passage"),
    (
        "fk_stance_feedback_stance_judgment_id_stance_judgment",
        "stance_feedback",
        "stance_judgment_id",
        "stance_judgment",
    ),
)


def upgrade() -> None:
    # Locks both tables while the new key checks the existing rows: instant while they are small
    # (passage_topic is empty before S14). On a large table, add it NOT VALID, then VALIDATE.
    for name, table, column, referred in _KEYS:
        op.drop_constraint(op.f(name), table, type_="foreignkey")
        op.create_foreign_key(op.f(name), table, referred, [column], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    for name, table, column, referred in _KEYS:
        op.drop_constraint(op.f(name), table, type_="foreignkey")
        op.create_foreign_key(op.f(name), table, referred, [column], ["id"])
