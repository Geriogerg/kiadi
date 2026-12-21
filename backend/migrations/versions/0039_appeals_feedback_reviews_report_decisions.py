# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appeals, reviews of feedback, and the decision a notice got (roadmap S25c, ADR-0036).

- ``appeal``: a contributor contests a decision a person took on their content, once per
  decision; it stays open until a later decision answers it (``upheld`` or ``reversed``), or is
  withdrawn when the account is deleted. One open appeal at a time per contribution (the one
  refused, or the one that published the statement hidden). Its explanation is the contributor's
  own words. The application role adds and reads appeals and only closes one (``status``,
  ``decided_at``, ``outcome_id``);
- ``stance_feedback_review``: what a moderator made of a feedback, once: kept for the evaluation,
  or dismissed. It goes with its feedback. The application role never changes a feedback; the
  owner's ``erase_feedback_comment`` erases the comment of a dismissed one only;
- ``report.decision_id`` and ``report.decision_sent_at``: the decision that answered a notice
  last, and when its sender was told. ``moderation_action.report_id`` already names a notice: the
  key is added after the column, so that the two tables can still be created and sorted;
- the purge also deletes the appeals no one needs any more (withdrawn ones, the closed ones of
  deleted accounts, answered ones after three years), and erases the fingerprints of notices in
  the order of their ids, as a decision locks them (as 0031 and 0032 did for links and sessions).

Going back refuses while an appeal, a review or the decision of a notice exists: none is ever
deleted.

Revision ID: 0039
Revises: 0038
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
PURGE = "purge_expired_client_data()"
ERASE = "erase_feedback_comment(uuid)"
_NOW = sa.text("now()")
REPORT_DECISION = "fk_report_decision_id_moderation_action"

# The columns and the body of 0032, unchanged but for the fingerprints of notices.
_COLUMNS = (
    "searches_deleted bigint, fingerprints_erased bigint, openings_deleted bigint,"
    " feedback_deleted bigint, moderation_fingerprints_erased bigint, reports_deleted bigint,"
    " replies_deleted bigint, reply_requesters_erased bigint, login_links_deleted bigint,"
    " sessions_deleted bigint"
)
_COLUMNS_OF_0039 = _COLUMNS + ", appeals_deleted bigint"
_HEAD = """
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
            GET DIAGNOSTICS reports_deleted = ROW_COUNT;"""
_FINGERPRINTS_OF_0026 = """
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
# A decision about a statement locks its open notices in the order of their ids: the purge
# locks the notices whose fingerprint it erases in that order first.
_FINGERPRINTS = """
            WITH notices AS (
                UPDATE public.report SET client_fingerprint_hash = NULL
                WHERE id IN (
                    SELECT id FROM public.report
                    WHERE client_fingerprint_hash IS NOT NULL
                      AND created_at < now() - interval '30 days'
                    ORDER BY id
                    FOR UPDATE
                )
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
# An open appeal waits for its answer: never purged. A withdrawn one, or a closed one whose
# account is deleted, has no use left; an answered one stays three years, like the notices.
_APPEALS = """
            DELETE FROM public.appeal AS a
            WHERE a.status = 'withdrawn'
               OR (a.status IN ('upheld', 'reversed')
                   AND a.decided_at < now() - interval '3 years')
               OR (a.status <> 'open' AND EXISTS (
                   SELECT 1 FROM public.app_user AS u
                   WHERE u.id = a.appellant_id AND u.deleted_at IS NOT NULL));
            GET DIAGNOSTICS appeals_deleted = ROW_COUNT;"""


def _create_purge(columns: str, body: str) -> None:
    """The purge, owned by the owner and run with its rights; only the application role runs it."""
    op.execute(f"DROP FUNCTION {PURGE}")
    op.execute(
        f"""
        CREATE FUNCTION {PURGE}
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
    op.execute(f"REVOKE ALL ON FUNCTION {PURGE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {PURGE} TO {ROLE}")


def _timestamp(name: str, *, nullable: bool, default: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=_NOW if default else None,
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "stance_feedback_review",
        sa.Column("feedback_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), nullable=False),
        _timestamp("reviewed_at", nullable=False, default=True),
        sa.CheckConstraint(
            "outcome IN ('kept', 'dismissed')", name=op.f("ck_stance_feedback_review_outcome_enum")
        ),
        sa.ForeignKeyConstraint(
            ["feedback_id"],
            ["stance_feedback.id"],
            name=op.f("fk_stance_feedback_review_feedback_id_stance_feedback"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["app_user.id"],
            name=op.f("fk_stance_feedback_review_reviewed_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("feedback_id", name=op.f("pk_stance_feedback_review")),
    )
    op.create_index(
        op.f("ix_stance_feedback_review_reviewed_by"), "stance_feedback_review", ["reviewed_by"]
    )
    op.execute(f"GRANT SELECT, INSERT ON stance_feedback_review TO {ROLE}")

    op.create_table(
        "appeal",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("appellant_id", sa.Uuid(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        _timestamp("created_at", nullable=False, default=True),
        _timestamp("decided_at", nullable=True),
        sa.Column("outcome_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "btrim(explanation) <> ''", name=op.f("ck_appeal_explanation_not_empty")
        ),
        sa.CheckConstraint(
            "char_length(explanation) <= 2000", name=op.f("ck_appeal_explanation_length")
        ),
        sa.CheckConstraint(
            "(status = 'open') = (decided_at IS NULL)",
            name=op.f("ck_appeal_decided_at_when_closed"),
        ),
        sa.CheckConstraint(
            "(outcome_id IS NOT NULL) = (status IN ('upheld', 'reversed'))",
            name=op.f("ck_appeal_outcome_when_answered"),
        ),
        sa.CheckConstraint(
            "outcome_id IS NULL OR outcome_id <> decision_id",
            name=op.f("ck_appeal_outcome_is_another_decision"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'upheld', 'reversed', 'withdrawn')",
            name=op.f("ck_appeal_status_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["appellant_id"], ["app_user.id"], name=op.f("fk_appeal_appellant_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_appeal_contribution_id_contribution"),
        ),
        sa.ForeignKeyConstraint(
            ["decision_id"],
            ["moderation_action.id"],
            name=op.f("fk_appeal_decision_id_moderation_action"),
        ),
        sa.ForeignKeyConstraint(
            ["outcome_id"],
            ["moderation_action.id"],
            name=op.f("fk_appeal_outcome_id_moderation_action"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_appeal")),
        sa.UniqueConstraint("decision_id", name=op.f("uq_appeal_decision_id")),
        sa.UniqueConstraint("outcome_id", name=op.f("uq_appeal_outcome_id")),
    )
    op.create_index(op.f("ix_appeal_appellant_id"), "appeal", ["appellant_id"])
    op.create_index(
        "ix_appeal_contribution_id_created_at", "appeal", ["contribution_id", "created_at"]
    )
    op.create_index(
        "uq_appeal_contribution_id_open",
        "appeal",
        ["contribution_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.execute(f"GRANT SELECT, INSERT ON appeal TO {ROLE}")
    op.execute(f"GRANT UPDATE (status, decided_at, outcome_id) ON appeal TO {ROLE}")

    op.add_column("report", sa.Column("decision_id", sa.Uuid(), nullable=True))
    op.add_column("report", _timestamp("decision_sent_at", nullable=True))
    op.create_foreign_key(
        op.f(REPORT_DECISION), "report", "moderation_action", ["decision_id"], ["id"]
    )
    op.create_index(op.f("ix_report_decision_id"), "report", ["decision_id"])
    op.create_check_constraint(
        op.f("ck_report_decision_when_closed"),
        "report",
        "decision_id IS NULL OR status IN ('actioned', 'rejected')",
    )
    op.create_check_constraint(
        op.f("ck_report_decision_sent_with_its_decision"),
        "report",
        "decision_sent_at IS NULL OR decision_id IS NOT NULL",
    )

    # « Sans suite » erases the comment of a feedback; the application role changes no feedback
    # itself: it asks the owner to, for a dismissed one only.
    op.execute(
        f"""
        CREATE FUNCTION {ERASE.replace("(uuid)", "(dismissed_feedback uuid)")}
        RETURNS boolean
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
            WITH erased AS (
                UPDATE public.stance_feedback AS f SET comment = NULL
                WHERE f.id = dismissed_feedback AND f.comment IS NOT NULL
                  AND EXISTS (
                      SELECT 1 FROM public.stance_feedback_review AS r
                      WHERE r.feedback_id = f.id AND r.outcome = 'dismissed')
                RETURNING 1
            )
            SELECT EXISTS (SELECT 1 FROM erased)
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {ERASE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ERASE} TO {ROLE}")

    _create_purge(_COLUMNS_OF_0039, _HEAD + _FINGERPRINTS + _REPLIES + _ACCOUNTS + _APPEALS)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM appeal)
               OR EXISTS (SELECT 1 FROM stance_feedback_review)
               OR EXISTS (SELECT 1 FROM report
                          WHERE decision_id IS NOT NULL OR decision_sent_at IS NOT NULL) THEN
                RAISE EXCEPTION 'cannot go back before 0039: an appeal, a review of a feedback'
                    ' or the decision of a notice would be lost';
            END IF;
        END
        $$
        """
    )
    _create_purge(_COLUMNS, _HEAD + _FINGERPRINTS_OF_0026 + _REPLIES + _ACCOUNTS)  # 0032's
    op.execute(f"DROP FUNCTION {ERASE}")
    op.drop_constraint(op.f("ck_report_decision_sent_with_its_decision"), "report", type_="check")
    op.drop_constraint(op.f("ck_report_decision_when_closed"), "report", type_="check")
    op.drop_index(op.f("ix_report_decision_id"), table_name="report")
    op.drop_constraint(op.f(REPORT_DECISION), "report", type_="foreignkey")
    op.drop_column("report", "decision_sent_at")
    op.drop_column("report", "decision_id")
    op.drop_index("uq_appeal_contribution_id_open", table_name="appeal")
    op.drop_index("ix_appeal_contribution_id_created_at", table_name="appeal")
    op.drop_index(op.f("ix_appeal_appellant_id"), table_name="appeal")
    op.drop_table("appeal")
    op.drop_index(
        op.f("ix_stance_feedback_review_reviewed_by"), table_name="stance_feedback_review"
    )
    op.drop_table("stance_feedback_review")
