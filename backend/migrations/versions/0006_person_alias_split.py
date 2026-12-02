# SPDX-License-Identifier: AGPL-3.0-or-later
"""Split the aliases of a person by what they may be used for.

``person.aliases`` held the names Wikidata gives, unfiltered: nicknames and misspellings
included. They help a visitor find a person, but they must never decide who said something.
The column becomes ``search_aliases``; a new ``match_aliases`` holds the names checked by a
maintainer (``persons.yaml``), the only aliases automatic speaker attribution may use.

Every alias stored so far came from Wikidata, so the rename is the whole data migration.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.alter_column("person", "aliases", new_column_name="search_aliases")
    op.add_column(
        "person",
        sa.Column(
            "match_aliases",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    # One column again: keep the curated names rather than lose them.
    op.execute(
        "UPDATE person SET search_aliases = search_aliases || match_aliases "
        "WHERE match_aliases <> '{}'"
    )
    op.drop_column("person", "match_aliases")
    op.alter_column("person", "search_aliases", new_column_name="aliases")
