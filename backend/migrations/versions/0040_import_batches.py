# SPDX-License-Identifier: AGPL-3.0-or-later
"""Batches of entries uploaded on the site, and the importer's role (roadmap S37, ADR-0037).

- ``contribution.kind`` takes ``import_batch``: one contribution holds the validated entries of
  a file, never the file;
- ``contribution.batch_id``: the batch a moderator accepted a proposal of a statement with;
  only such a proposal names one;
- ``statement`` and ``passage``: ``verification_level`` takes ``sample_checked``, the level of
  the words of an accepted batch (public: the rule that keeps ``pending`` and ``rejected``
  words out of public view does not change);
- ``batch_sample``: the lines of a batch the worker checks, drawn once at its first claim; the
  application role adds and reads it, never changes it;
- ``app_user.roles``: ``moderator`` (an administrator account) and ``importer`` (a person's
  account), nothing else. The upgrade stops, naming the rule, if an account breaks it.

Going back refuses while a batch, a sample or a word checked on a sample exists, or while an
account has the importer's role: none is deleted to go back.

Revision ID: 0040
Revises: 0039
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"

KINDS = (
    "'add_person', 'add_source', 'add_statement', 'correct_statement', 'fix_attribution',"
    " 'add_context'"
)
LEVELS = (
    "'official', 'auto_verified', 'quote_found_unrated_source', 'unverifiable', 'human_verified'"
)
NOT_YET = "'pending', 'rejected'"
ROLES_BY_KIND = (
    "roles <@ ARRAY['moderator', 'importer']::text[]"
    " AND (kind = 'admin' OR NOT 'moderator' = ANY (roles))"
    " AND (kind = 'human' OR NOT 'importer' = ANY (roles))"
)


def _levels(*, sample: bool) -> str:
    return f"{LEVELS}, 'sample_checked', {NOT_YET}" if sample else f"{LEVELS}, {NOT_YET}"


def _kinds(*, batch: bool) -> str:
    return f"{KINDS}, 'import_batch'" if batch else KINDS


def _redraw(*, new: bool) -> None:
    op.drop_constraint(op.f("ck_contribution_kind_enum"), "contribution", type_="check")
    op.create_check_constraint(
        op.f("ck_contribution_kind_enum"), "contribution", f"kind IN ({_kinds(batch=new)})"
    )
    for table in ("statement", "passage"):
        op.drop_constraint(op.f(f"ck_{table}_verification_level_enum"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_verification_level_enum"),
            table,
            f"verification_level IN ({_levels(sample=new)})",
        )


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM app_user WHERE NOT ({ROLES_BY_KIND})) THEN
                RAISE EXCEPTION 'cannot apply 0040: an account has a role its kind may not have'
                    ' (moderator: administrator accounts only; importer: persons'' accounts only;'
                    ' no other role)';
            END IF;
        END
        $$
        """
    )
    op.create_check_constraint(op.f("ck_app_user_roles_by_kind"), "app_user", ROLES_BY_KIND)
    _redraw(new=True)

    op.add_column("contribution", sa.Column("batch_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_contribution_batch_id_contribution"),
        "contribution",
        "contribution",
        ["batch_id"],
        ["id"],
    )
    op.create_index(
        "ix_contribution_batch_id",
        "contribution",
        ["batch_id"],
        postgresql_where=sa.text("batch_id IS NOT NULL"),
    )
    op.create_check_constraint(
        op.f("ck_contribution_batch_of_a_statement"),
        "contribution",
        "batch_id IS NULL OR kind = 'add_statement'",
    )

    op.create_table(
        "batch_sample",
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("seed", sa.Text(), nullable=False),
        sa.Column("lines", sa.ARRAY(sa.Integer()), nullable=False),
        sa.Column("drawn_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("btrim(seed) <> ''", name=op.f("ck_batch_sample_seed_not_empty")),
        sa.CheckConstraint("cardinality(lines) >= 1", name=op.f("ck_batch_sample_lines_not_empty")),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["contribution.id"], name=op.f("fk_batch_sample_batch_id_contribution")
        ),
        sa.PrimaryKeyConstraint("batch_id", name=op.f("pk_batch_sample")),
    )
    op.execute(f"GRANT SELECT, INSERT ON batch_sample TO {ROLE}")


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM contribution
                       WHERE kind = 'import_batch' OR batch_id IS NOT NULL)
               OR EXISTS (SELECT 1 FROM batch_sample)
               OR EXISTS (SELECT 1 FROM statement WHERE verification_level = 'sample_checked')
               OR EXISTS (SELECT 1 FROM app_user WHERE 'importer' = ANY (roles)) THEN
                RAISE EXCEPTION 'cannot go back before 0040: a batch, its sample, a word checked'
                    ' on a sample or an importer would be lost';
            END IF;
        END
        $$
        """
    )
    op.drop_table("batch_sample")
    op.drop_constraint(op.f("ck_contribution_batch_of_a_statement"), "contribution", type_="check")
    op.drop_index("ix_contribution_batch_id", table_name="contribution")
    op.drop_constraint(
        op.f("fk_contribution_batch_id_contribution"), "contribution", type_="foreignkey"
    )
    op.drop_column("contribution", "batch_id")
    _redraw(new=False)
    op.drop_constraint(op.f("ck_app_user_roles_by_kind"), "app_user", type_="check")
