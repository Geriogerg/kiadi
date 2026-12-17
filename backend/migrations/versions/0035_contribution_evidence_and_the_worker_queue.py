# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks of contributions: their queue, their steps and their evidence (S21, ADR-0034).

- ``contribution_evidence``: the copy of the page a contribution is held for review on (point 8):
  where its file is kept, its SHA-256, the address it was read at (after redirections) and when.
  Written once by the decision; the application role reads, adds and deletes one (the purge
  deletes it with its file, point 9), never changes one;
- ``contribution``: a partial index on ``(created_at, id)`` of those that wait for their checks,
  the worker's queue (point 1);
- ``pipeline_step`` (unused until now, empty): its status is one of ``running``, ``failed`` and
  ``done``; its attempts count from zero; ``last_error`` holds a fixed code, never the text of an
  exception (point 17);
- ``source_archive.status`` takes ``expired``: a private copy deleted past its retention, whose
  row stays (point 9).

Revision ID: 0035
Revises: 0034
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
QUEUE = "ix_contribution_submitted_created_at_id"
ARCHIVE_STATUS = "ck_source_archive_status_enum"
STEP_STATUS = "ck_pipeline_step_status_enum"
STEP_ATTEMPTS = "ck_pipeline_step_attempts_not_negative"
STEP_ERROR = "ck_pipeline_step_last_error_code"


def upgrade() -> None:
    op.create_table(
        "contribution_evidence",
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("final_url", sa.Text(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "btrim(storage_key) <> ''",
            name=op.f("ck_contribution_evidence_storage_key_not_empty"),
        ),
        sa.CheckConstraint(
            "final_url ~ '^https?://[^/]+'", name=op.f("ck_contribution_evidence_final_url_http")
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_contribution_evidence_sha256_hex")
        ),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_contribution_evidence_contribution_id_contribution"),
        ),
        sa.PrimaryKeyConstraint("contribution_id", name=op.f("pk_contribution_evidence")),
    )
    op.execute(f"GRANT SELECT, INSERT, DELETE ON contribution_evidence TO {ROLE}")

    op.create_index(
        QUEUE,
        "contribution",
        ["created_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'submitted'"),
    )

    op.create_check_constraint(
        op.f(STEP_STATUS), "pipeline_step", "status IN ('running', 'failed', 'done')"
    )
    op.create_check_constraint(op.f(STEP_ATTEMPTS), "pipeline_step", "attempts >= 0")
    op.create_check_constraint(
        op.f(STEP_ERROR),
        "pipeline_step",
        "last_error IS NULL OR last_error ~ '^[a-z][a-z0-9_]{0,63}$'",
    )

    op.drop_constraint(op.f(ARCHIVE_STATUS), "source_archive", type_="check")
    op.create_check_constraint(
        op.f(ARCHIVE_STATUS), "source_archive", "status IN ('pending', 'ok', 'failed', 'expired')"
    )


def downgrade() -> None:
    # An archive marked expired has no copy any more: restoring the check fails while one is.
    op.drop_constraint(op.f(ARCHIVE_STATUS), "source_archive", type_="check")
    op.create_check_constraint(
        op.f(ARCHIVE_STATUS), "source_archive", "status IN ('pending', 'ok', 'failed')"
    )

    op.drop_constraint(op.f(STEP_ERROR), "pipeline_step", type_="check")
    op.drop_constraint(op.f(STEP_ATTEMPTS), "pipeline_step", type_="check")
    op.drop_constraint(op.f(STEP_STATUS), "pipeline_step", type_="check")

    op.drop_index(
        QUEUE, table_name="contribution", postgresql_where=sa.text("status = 'submitted'")
    )

    op.execute(f"REVOKE ALL ON contribution_evidence FROM {ROLE}")
    op.drop_table("contribution_evidence")
