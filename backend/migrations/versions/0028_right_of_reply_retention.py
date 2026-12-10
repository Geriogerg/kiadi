# SPDX-License-Identifier: AGPL-3.0-or-later
"""Requests for a right of reply have their retention period (roadmap S15).

A closed request is kept 3 years after its decision (maintainer's decision of 2026-12-10; the
duration is proposed, docs/legal/retention.md is not validated yet):

- ``purge_expired_client_data()`` deletes the requests refused more than 3 years ago, and
  erases who asked in those published more than 3 years ago: a published reply is shown next to
  its statement and stays, without the name, the address and the identity check of who sent it.
  An open request is never touched, whatever its age. It reports both (a seventh and an eighth
  column: the function is dropped and created again, with the same owner, rights and settings
  as in 0026);
- ``requester_name`` may be empty for a published request only: the database still refuses
  an open or refused request without the name of who asks.

The application role keeps its rights: it never held DELETE on ``right_of_reply``.

Revision ID: 0028
Revises: 0027
"""

from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
FUNCTION = "purge_expired_client_data()"
TABLE = "right_of_reply"
NAMED = "ck_right_of_reply_requester_named_unless_published"

_COLUMNS = (
    "searches_deleted bigint, fingerprints_erased bigint, openings_deleted bigint,"
    " feedback_deleted bigint, moderation_fingerprints_erased bigint, reports_deleted bigint"
)
# The body of 0026, unchanged.
_OF_0026 = """
            DELETE FROM public.claim_query WHERE created_at < now() - interval '12 months';
            GET DIAGNOSTICS searches_deleted = ROW_COUNT;
            UPDATE public.claim_query SET client_fingerprint_hash = NULL
            WHERE client_fingerprint_hash IS NOT NULL
              AND created_at < now() - interval '30 days';
            GET DIAGNOSTICS fingerprints_erased = ROW_COUNT;
            DELETE FROM public.claim_stream_opening
            WHERE created_at < now() - interval '30 days';
            GET DIAGNOSTICS openings_deleted = ROW_COUNT;
            DELETE FROM public.stance_feedback WHERE created_at < now() - interval '12 months';
            GET DIAGNOSTICS feedback_deleted = ROW_COUNT;
            DELETE FROM public.report
            WHERE status IN ('actioned', 'rejected')
              AND decided_at < now() - interval '3 years';
            GET DIAGNOSTICS reports_deleted = ROW_COUNT;
            WITH notices AS (
                UPDATE public.report SET client_fingerprint_hash = NULL
                WHERE client_fingerprint_hash IS NOT NULL
                  AND created_at < now() - interval '30 days'
                RETURNING 1
            ), requests AS (
                UPDATE public.right_of_reply SET client_fingerprint_hash = NULL
                WHERE client_fingerprint_hash IS NOT NULL
                  AND received_at < now() - interval '30 days'
                RETURNING 1
            )
            SELECT (SELECT count(*) FROM notices) + (SELECT count(*) FROM requests)
            INTO moderation_fingerprints_erased;"""
_REPLIES = """
            DELETE FROM public.right_of_reply
            WHERE status = 'refused' AND decided_at < now() - interval '3 years';
            GET DIAGNOSTICS replies_deleted = ROW_COUNT;
            UPDATE public.right_of_reply
            SET requester_name = NULL, requester_email_encrypted = NULL,
                identity_check = '{}'::jsonb
            WHERE status = 'published' AND decided_at < now() - interval '3 years'
              AND (requester_name IS NOT NULL OR requester_email_encrypted IS NOT NULL
                   OR identity_check <> '{}'::jsonb);
            GET DIAGNOSTICS reply_requesters_erased = ROW_COUNT;"""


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
    op.alter_column(TABLE, "requester_name", nullable=True)
    op.create_check_constraint(
        op.f(NAMED), TABLE, "requester_name IS NOT NULL OR status = 'published'"
    )
    _create_purge(
        _COLUMNS + ", replies_deleted bigint, reply_requesters_erased bigint",
        _OF_0026 + _REPLIES,
    )


def downgrade() -> None:
    _create_purge(_COLUMNS, _OF_0026)  # the function of 0026
    # A published request whose sender was erased has no name left to give back.
    op.execute(f"UPDATE {TABLE} SET requester_name = '[effacé]' WHERE requester_name IS NULL")
    op.drop_constraint(op.f(NAMED), TABLE, type_="check")
    op.alter_column(TABLE, "requester_name", nullable=False)
