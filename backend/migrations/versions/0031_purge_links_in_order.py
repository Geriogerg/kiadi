# SPDX-License-Identifier: AGPL-3.0-or-later
"""The purge deletes the expired links in the order of their ids (review of S19, ADR-0032).

``purge_expired_client_data()`` deleted the expired links in the order of the table. A key
rotation (``paroles ops rotate-pii-key``) and the deletion of an account lock several links in
the order of their ids: with two links stored the other way round, each statement held one and
waited for the other, and PostgreSQL ended one of them. The purge now locks the links in the
order of their ids first. The function keeps its columns, its owner, its rights and its
settings (the body of 0030 otherwise unchanged).

Revision ID: 0031
Revises: 0030
"""

from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
FUNCTION = "purge_expired_client_data()"

# The columns and the body of 0028, unchanged.
_COLUMNS = (
    "searches_deleted bigint, fingerprints_erased bigint, openings_deleted bigint,"
    " feedback_deleted bigint, moderation_fingerprints_erased bigint, reports_deleted bigint"
)
_COLUMNS_OF_0028 = _COLUMNS + ", replies_deleted bigint, reply_requesters_erased bigint"
_COLUMNS_OF_0030 = _COLUMNS_OF_0028 + ", login_links_deleted bigint, sessions_deleted bigint"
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
# The accounts' part of 0030 (for the downgrade), then of this migration: the expired links are
# locked in the order of their ids before they are deleted.
_ACCOUNTS_OF_0030 = """
            DELETE FROM public.login_link WHERE expires_at < now() - interval '1 day';
            GET DIAGNOSTICS login_links_deleted = ROW_COUNT;
            DELETE FROM public.user_session
            WHERE coalesce(revoked_at, expires_at) < now() - interval '1 day';
            GET DIAGNOSTICS sessions_deleted = ROW_COUNT;"""
_ACCOUNTS = """
            DELETE FROM public.login_link WHERE id IN (
                SELECT id FROM public.login_link
                WHERE expires_at < now() - interval '1 day'
                ORDER BY id
                FOR UPDATE
            );
            GET DIAGNOSTICS login_links_deleted = ROW_COUNT;
            DELETE FROM public.user_session
            WHERE coalesce(revoked_at, expires_at) < now() - interval '1 day';
            GET DIAGNOSTICS sessions_deleted = ROW_COUNT;"""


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
    _create_purge(_COLUMNS_OF_0030, _OF_0026 + _REPLIES + _ACCOUNTS)


def downgrade() -> None:
    _create_purge(_COLUMNS_OF_0030, _OF_0026 + _REPLIES + _ACCOUNTS_OF_0030)  # the function of 0030
