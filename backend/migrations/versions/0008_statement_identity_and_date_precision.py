# SPDX-License-Identifier: AGPL-3.0-or-later
"""Date precision of statements and sources; how a statement is found again on re-import.

The entry format (docs/11-format-entree.md, ADR-0011) writes a date as YYYY, YYYY-MM or
YYYY-MM-DD: a statement and a source now keep how much of their date is known, like the
affiliations (migration 0005), so a day or a month nobody stated is never shown.

A re-import must never create a duplicate (§11.5). A statement is identified in its source by the
identifier of its original record (`source_record_id`), else by the SHA-256 of its text
(`text_sha256`). PostgreSQL has no immutable SHA-256 of a text (`convert_to` is only stable), so
the application computes the hash on every write; the CHECK guards its form and a test checks
that it matches the text.

Existing rows: a stored date is taken as known to the day (the importers wrote exact dates);
the hash of existing texts is computed here.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

PRECISIONS = "'day', 'month', 'year'"
DATED = (("source", "published_at"), ("statement", "spoken_at"))


def upgrade() -> None:
    for table, column in DATED:
        precision = f"{column}_precision"
        op.add_column(table, sa.Column(precision, sa.Text(), nullable=True))
        op.execute(f"UPDATE {table} SET {precision} = 'day' WHERE {column} IS NOT NULL")
        op.create_check_constraint(
            op.f(f"ck_{table}_{precision}_enum"), table, f"{precision} IN ({PRECISIONS})"
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_{precision}_with_date"),
            table,
            f"({column} IS NULL) = ({precision} IS NULL)",
        )

    op.add_column("statement", sa.Column("source_record_id", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_statement_source_record_id_not_empty"),
        "statement",
        "btrim(source_record_id) <> ''",
    )
    op.add_column("statement", sa.Column("text_sha256", sa.Text(), nullable=True))
    op.execute("UPDATE statement SET text_sha256 = encode(sha256(convert_to(text, 'UTF8')), 'hex')")
    op.alter_column("statement", "text_sha256", nullable=False)
    op.create_check_constraint(
        op.f("ck_statement_text_sha256_hex"), "statement", "text_sha256 ~ '^[0-9a-f]{64}$'"
    )
    op.create_index(
        "uq_statement_source_id_source_record_id",
        "statement",
        ["source_id", "source_record_id"],
        unique=True,
        postgresql_where=sa.text("source_record_id IS NOT NULL"),
    )
    op.create_index(
        "uq_statement_source_id_text_sha256",
        "statement",
        ["source_id", "text_sha256"],
        unique=True,
        postgresql_where=sa.text("source_record_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_statement_source_id_text_sha256", table_name="statement")
    op.drop_index("uq_statement_source_id_source_record_id", table_name="statement")
    op.drop_constraint(op.f("ck_statement_text_sha256_hex"), "statement", type_="check")
    op.drop_column("statement", "text_sha256")
    op.drop_constraint(op.f("ck_statement_source_record_id_not_empty"), "statement", type_="check")
    op.drop_column("statement", "source_record_id")
    for table, column in reversed(DATED):
        precision = f"{column}_precision"
        op.drop_constraint(op.f(f"ck_{table}_{precision}_with_date"), table, type_="check")
        op.drop_constraint(op.f(f"ck_{table}_{precision}_enum"), table, type_="check")
        op.drop_column(table, precision)
