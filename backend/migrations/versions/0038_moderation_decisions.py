# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decisions of the moderation on the site (roadmap S25, ADR-0036).

``moderation_action`` held decisions about statements only (S15). From S25 a decision names:

- a statement (``hide``, ``restore``, ``remove_legal``, ``uphold``);
- a contribution: a held one published or refused, a proposed person accepted or refused
  (``approve``, ``reject``);
- a notice closed without acting on the content (``reject_report``).

The target CHECK of 0023 becomes the enum CHECK of the domain's ``DecisionTarget``; the action
CHECK lists the new kinds. Two columns:

- ``sent_to_author``: whether the facts were written to be sent to the author of the content (the
  S25 forms say they are); false for the decisions of S15, whose facts are never sent;
- ``attestations``: what a moderator who approves states they checked themselves (fixed words).

The application role keeps its rights: it adds and reads decisions, and may only set
``notified_at``. Going back refuses while a decision uses what only this revision allows: a
decision is never deleted.

Revision ID: 0038
Revises: 0037
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | None = None
depends_on: str | None = None

TABLE = "moderation_action"
OLD_TARGET = "ck_moderation_action_target_is_statement"
TARGET = "ck_moderation_action_target_type_enum"
ACTION = "ck_moderation_action_action_enum"
ATTESTATIONS = "ck_moderation_action_attestations_enum"

_OLD_ACTIONS = ("hide", "restore", "remove_legal", "relabel", "correct_attribution")
_ACTIONS = (*_OLD_ACTIONS, "approve", "reject", "reject_report", "uphold")
_TARGETS = ("statement", "contribution", "report")
_ATTESTATIONS = ("read_at_source", "persons_words")


def _listed(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.drop_constraint(op.f(OLD_TARGET), TABLE, type_="check")
    op.create_check_constraint(op.f(TARGET), TABLE, f"target_type IN ({_listed(_TARGETS)})")
    op.drop_constraint(op.f(ACTION), TABLE, type_="check")
    op.create_check_constraint(op.f(ACTION), TABLE, f"action IN ({_listed(_ACTIONS)})")
    op.add_column(
        TABLE,
        sa.Column("sent_to_author", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        TABLE,
        sa.Column(
            "attestations",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f(ATTESTATIONS), TABLE, f"attestations <@ ARRAY[{_listed(_ATTESTATIONS)}]::text[]"
    )


def downgrade() -> None:
    # A decision the older schema cannot hold makes these CHECKs fail: nothing is deleted.
    op.drop_constraint(op.f(ATTESTATIONS), TABLE, type_="check")
    op.drop_column(TABLE, "attestations")
    op.drop_column(TABLE, "sent_to_author")
    op.drop_constraint(op.f(ACTION), TABLE, type_="check")
    op.create_check_constraint(op.f(ACTION), TABLE, f"action IN ({_listed(_OLD_ACTIONS)})")
    op.drop_constraint(op.f(TARGET), TABLE, type_="check")
    op.create_check_constraint(op.f(OLD_TARGET), TABLE, "target_type = 'statement'")
