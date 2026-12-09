# SPDX-License-Identifier: AGPL-3.0-or-later
"""Feedback on a stance label is kept 12 months and written once (roadmap S12).

"Ce classement me semble faux" writes ``stance_feedback`` from S12 on, with a free comment that
may hold personal data (docs/legal/retention.md). Before anything writes it:

- ``purge_expired_client_data()`` also deletes the feedback older than 12 months, and reports
  how many (a fourth column: the function is dropped and created again, with the same owner,
  rights and settings as in 0018);
- the application role no longer updates feedback: it records and reads it. It never held
  DELETE on it; feedback goes with its label (``ON DELETE CASCADE``, 0019) or with the purge;
- an index on the time of a feedback serves the purge.

Revision ID: 0020
Revises: 0019
"""

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
FUNCTION = "purge_expired_client_data()"

_SEARCHES = """
            DELETE FROM public.claim_query WHERE created_at < now() - interval '12 months';
            GET DIAGNOSTICS searches_deleted = ROW_COUNT;
            UPDATE public.claim_query SET client_fingerprint_hash = NULL
            WHERE client_fingerprint_hash IS NOT NULL
              AND created_at < now() - interval '30 days';
            GET DIAGNOSTICS fingerprints_erased = ROW_COUNT;
            DELETE FROM public.claim_stream_opening
            WHERE created_at < now() - interval '30 days';
            GET DIAGNOSTICS openings_deleted = ROW_COUNT;"""
_FEEDBACK = """
            DELETE FROM public.stance_feedback WHERE created_at < now() - interval '12 months';
            GET DIAGNOSTICS feedback_deleted = ROW_COUNT;"""


def _create_purge(columns: str, body: str) -> None:
    """The purge, owned by the owner and run with its rights; only the application role runs it."""
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute(
        f"""
        CREATE FUNCTION {FUNCTION}
        RETURNS TABLE ({columns})
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
        BEGIN{body}
            RETURN NEXT;
        END
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {ROLE}")


def upgrade() -> None:
    op.create_index(
        "ix_stance_feedback_created_at", "stance_feedback", ["created_at"], unique=False
    )
    _create_purge(
        "searches_deleted bigint, fingerprints_erased bigint, openings_deleted bigint,"
        " feedback_deleted bigint",
        _SEARCHES + _FEEDBACK,
    )
    op.execute(f"REVOKE UPDATE ON stance_feedback FROM {ROLE}")


def downgrade() -> None:
    op.execute(f"GRANT UPDATE ON stance_feedback TO {ROLE}")
    _create_purge(
        "searches_deleted bigint, fingerprints_erased bigint, openings_deleted bigint", _SEARCHES
    )
    op.drop_index("ix_stance_feedback_created_at", table_name="stance_feedback")
