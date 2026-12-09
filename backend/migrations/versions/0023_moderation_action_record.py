# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decisions of moderators: what the database refuses, and what may change (roadmap S15).

``moderation_action`` exists since 0001 and is empty: nothing wrote it. Before
``paroles moderation hide|restore|remove-legal`` does:

- a decision is a legal record, so the database itself refuses one without the facts or the
  ground it rests on, and one about anything but a statement (its passages follow it);
- the application role adds decisions and reads them, and rewrites none: of a stored decision
  it may only set ``notified_at`` (when the author of the content was told). No other UPDATE,
  no DELETE (it never had it).

Revision ID: 0023
Revises: 0022
"""

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
TABLE = "moderation_action"
FACTS = "ck_moderation_action_facts_and_circumstances_not_empty"
GROUND = "ck_moderation_action_legal_or_policy_ground_not_empty"
TARGET = "ck_moderation_action_target_is_statement"


def upgrade() -> None:
    op.create_check_constraint(op.f(FACTS), TABLE, "btrim(facts_and_circumstances) <> ''")
    op.create_check_constraint(op.f(GROUND), TABLE, "btrim(legal_or_policy_ground) <> ''")
    op.create_check_constraint(op.f(TARGET), TABLE, "target_type = 'statement'")
    op.execute(f"REVOKE UPDATE ON {TABLE} FROM {ROLE}")
    op.execute(f"GRANT UPDATE (notified_at) ON {TABLE} TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE (notified_at) ON {TABLE} FROM {ROLE}")
    op.execute(f"GRANT UPDATE ON {TABLE} TO {ROLE}")
    op.drop_constraint(op.f(TARGET), TABLE, type_="check")
    op.drop_constraint(op.f(GROUND), TABLE, type_="check")
    op.drop_constraint(op.f(FACTS), TABLE, type_="check")
