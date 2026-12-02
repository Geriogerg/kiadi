# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leave unverifiable passages out of `passage.is_searchable`.

ADR-0009 hides unverifiable content from the default search. `is_searchable` was only
`visibility = 'public'`, so a search filtering on it, as every read route does, would have shown
unverifiable passages by default. It is now the default search itself; the search that opts in
to unverifiable content filters on `visibility = 'public'` instead.

PostgreSQL 17+ changes the expression of a stored generated column in place and recomputes
every row (`ALTER COLUMN ... SET EXPRESSION`).

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

SEARCHABLE = "visibility = 'public' AND verification_level <> 'unverifiable'"
PUBLIC = "visibility = 'public'"


def _set_expression(expression: str) -> None:
    op.execute(f"ALTER TABLE passage ALTER COLUMN is_searchable SET EXPRESSION AS ({expression})")


def upgrade() -> None:
    _set_expression(SEARCHABLE)


def downgrade() -> None:
    _set_expression(PUBLIC)
