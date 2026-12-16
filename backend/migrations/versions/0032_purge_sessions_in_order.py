# SPDX-License-Identifier: AGPL-3.0-or-later
"""The purge deletes the ended sessions in the order of their ids (review of S19, ADR-0032).

``purge_expired_client_data()`` deleted the ended sessions in the order of the table. The
deletion of an account deletes its sessions in the order of their ids: with two sessions met
the other way round (a sign-out writes a session's row again, after the others), each statement
held one and waited for the other. The purge now locks them in the order of their ids first,
as it does the links since 0031. The function keeps its columns, its owner, its rights and its
settings (the body of 0031 otherwise unchanged).

Revision ID: 0032
Revises: 0031
"""

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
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
# The accounts' part of 0031 (for the downgrade), then of this migration: the ended sessions are
# locked in the order of their ids before they are deleted, as the expired links already are.
_ACCOUNTS_OF_0031 = """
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
_ACCOUNTS = """
            DELETE FROM public.login_link WHERE id IN (
                SELECT id FROM public.login_link
                WHERE expires_at < now() - interval '1 day'
                ORDER BY id
                FOR UPDATE
            );
            GET DIAGNOSTICS login_links_deleted = ROW_COUNT;
            DELETE FROM public.user_session WHERE id IN (
                SELECT id FROM public.user_session
                WHERE coalesce(revoked_at, expires_at) < now() - interval '1 day'
                ORDER BY id
                FOR UPDATE
            );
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
    _create_purge(_COLUMNS_OF_0030, _OF_0026 + _REPLIES + _ACCOUNTS_OF_0031)  # the function of 0031
