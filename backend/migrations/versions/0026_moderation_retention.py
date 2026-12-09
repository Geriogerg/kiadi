# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices and reply requests have their retention periods (roadmap S15).

The durations are the proposed ones (docs/legal/retention.md is not validated yet):

- ``purge_expired_client_data()`` also erases the client fingerprints of the notices and of the
  requests for a right of reply older than 30 days (they serve the rate limit only), and deletes
  the notices closed for more than 3 years (``actioned`` or ``rejected``, counted from
  ``decided_at``). An open notice is never deleted, whatever its age. It reports both (a fifth
  and a sixth column: the function is dropped and created again, with the same owner, rights
  and settings as in 0018 and 0020);
- the decision that answered a deleted notice stays, without it: ``moderation_action.report_id``
  is emptied when its notice goes (``ON DELETE SET NULL``). Nothing else refers to a notice;
- an index on the time a notice was closed serves the purge.

The application role keeps its rights: it never held DELETE on ``report``, and still sets
only ``notified_at`` on a stored decision (the foreign key empties ``report_id`` as the owner).

Revision ID: 0026
Revises: 0025
"""

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
FUNCTION = "purge_expired_client_data()"
REPORT = "fk_moderation_action_report_id_report"
DECIDED = "ix_report_decided_at"

_COLUMNS = (
    "searches_deleted bigint, fingerprints_erased bigint, openings_deleted bigint,"
    " feedback_deleted bigint"
)
_SEARCHES_AND_FEEDBACK = """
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
            GET DIAGNOSTICS feedback_deleted = ROW_COUNT;"""
_MODERATION = """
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


def _refer_to_report(*, ondelete: str | None) -> None:
    op.drop_constraint(op.f(REPORT), "moderation_action", type_="foreignkey")
    op.create_foreign_key(
        op.f(REPORT), "moderation_action", "report", ["report_id"], ["id"], ondelete=ondelete
    )


def upgrade() -> None:
    _refer_to_report(ondelete="SET NULL")
    op.create_index(op.f(DECIDED), "report", ["decided_at"], unique=False)
    _create_purge(
        _COLUMNS + ", moderation_fingerprints_erased bigint, reports_deleted bigint",
        _SEARCHES_AND_FEEDBACK + _MODERATION,
    )


def downgrade() -> None:
    _create_purge(_COLUMNS, _SEARCHES_AND_FEEDBACK)  # the function of 0020
    op.drop_index(op.f(DECIDED), table_name="report")
    _refer_to_report(ondelete=None)
