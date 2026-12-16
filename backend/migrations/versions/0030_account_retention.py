# SPDX-License-Identifier: AGPL-3.0-or-later
"""The links and the sessions of accounts have their retention period (roadmap S19, ADR-0032).

``purge_expired_client_data()`` now also deletes (docs/legal/retention.md):

- a link sent by mail the day after it expired: used or not, it opens nothing any more, and a
  sign-up that was never opened takes its encrypted address with it;
- a session the day after it ended, by its expiry or by a logout.

It reports both (a ninth and a tenth column: the function is dropped and created again, with the
same owner, rights and settings as in 0028). The accepted CGU stay with their account.

Revision ID: 0030
Revises: 0029
"""

from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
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
_ACCOUNTS = """
            DELETE FROM public.login_link WHERE expires_at < now() - interval '1 day';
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
    _create_purge(
        _COLUMNS_OF_0028 + ", login_links_deleted bigint, sessions_deleted bigint",
        _OF_0026 + _REPLIES + _ACCOUNTS,
    )


def downgrade() -> None:
    _create_purge(_COLUMNS_OF_0028, _OF_0026 + _REPLIES)  # the function of 0028
