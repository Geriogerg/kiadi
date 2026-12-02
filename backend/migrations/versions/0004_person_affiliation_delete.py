# SPDX-License-Identifier: AGPL-3.0-or-later
"""Let the application role replace the affiliation rows of a person.

``person_affiliation`` is a projection of the person's current state: the affiliations are
part of every ``person`` snapshot kept in ``revision``, which stays append-only. When the set
changes, the repository replaces the rows, which needs DELETE on this one table.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON person_affiliation TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON person_affiliation FROM {ROLE}")
