# SPDX-License-Identifier: AGPL-3.0-or-later
"""Before the first contribution is published (roadmap S21, ADR-0034 points 1 and 10).

- ``retired_handle``: the handle of a deleted account, as a keyed fingerprint (HMAC, never the
  handle), written in the deletion's transaction; sign-up, the opening of a sign-up link and
  ``admin add-moderator`` refuse it as a taken handle. The application role reads and adds,
  never changes nor removes one;
- ``verification_check``: the checks of a decision are written once; the application role may no
  longer change them (it never could remove them).

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.create_table(
        "retired_handle",
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "fingerprint ~ '^[0-9a-f]{64}$'", name=op.f("ck_retired_handle_fingerprint_hex")
        ),
        sa.PrimaryKeyConstraint("fingerprint", name=op.f("pk_retired_handle")),
    )
    op.execute(f"GRANT SELECT, INSERT ON retired_handle TO {ROLE}")
    op.execute(f"REVOKE UPDATE ON verification_check FROM {ROLE}")


def downgrade() -> None:
    op.execute(f"GRANT UPDATE ON verification_check TO {ROLE}")
    op.execute(f"REVOKE ALL ON retired_handle FROM {ROLE}")
    op.drop_table("retired_handle")
