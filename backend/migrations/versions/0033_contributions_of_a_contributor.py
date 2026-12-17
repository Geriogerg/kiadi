# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contributions of people (roadmap S20, ADR-0033).

- ``contribution`` is read by its contributor, newest first, and counted over the window of the
  quota: an index on (contributor_id, created_at, id) replaces the one on contributor_id alone,
  which it also serves as the index of the foreign key;
- what a contributor sent stays as it was sent: the application role may change only the status
  and the decision of a contribution (column grants), never its payload, its kind, its author or
  its date.

Revision ID: 0033
Revises: 0032
"""

from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.create_index(
        op.f("ix_contribution_contributor_id_created_at"),
        "contribution",
        ["contributor_id", "created_at", "id"],
    )
    op.drop_index(op.f("ix_contribution_contributor_id"), table_name="contribution")
    op.execute(f"REVOKE UPDATE ON contribution FROM {ROLE}")
    op.execute(f"GRANT UPDATE (status, decided_at, decision_reason) ON contribution TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ON contribution FROM {ROLE}")
    op.execute(f"GRANT UPDATE ON contribution TO {ROLE}")
    op.create_index(op.f("ix_contribution_contributor_id"), "contribution", ["contributor_id"])
    op.drop_index(op.f("ix_contribution_contributor_id_created_at"), table_name="contribution")
