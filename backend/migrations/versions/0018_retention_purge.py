# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention purge and narrower rights for the application role (roadmap R15, M-15, m-02).

- ``purge_expired_client_data()``, owned by the owner and run with its rights (``SECURITY
  DEFINER``), applies docs/legal/retention.md: searches older than 12 months are deleted (their
  summary and stream openings by cascade), the client fingerprints of the others are erased
  after 30 days, and the stream openings, whose fingerprint cannot be erased, are deleted after
  30 days. The durations and the clock are the database's: the caller chooses nothing. Only the
  application role may run it (``paroles ops purge``).
- The application role no longer updates nor deletes searches: it records and reads them.
- It updates a passage only in what a new cut or a vector changes (column privileges): never
  its text, its statement or the copies of the statement's fields (those follow the statement
  through the composite foreign key).
- Two indexes serve the purge: the time of a stream opening, and the time of the searches that
  still hold a fingerprint (partial), so that a daily run reads only the day's searches.

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
FUNCTION = "purge_expired_client_data()"
# What a new cut (repositories.SqlPassageRepository.replace_for_statement), a revised statement
# (its time and date) and the vector index change on a passage.
PASSAGE_COLUMNS = (
    "ordinal",
    "language",
    "char_start",
    "char_end",
    "start_ms",
    "end_ms",
    "spoken_at",
    "prev_passage_id",
    "next_passage_id",
    "segmenter_version",
    "embedding",
    "embedding_model",
)


def upgrade() -> None:
    op.create_index(
        "ix_claim_stream_opening_created_at", "claim_stream_opening", ["created_at"], unique=False
    )
    op.create_index(
        "ix_claim_query_created_at_with_fingerprint",
        "claim_query",
        ["created_at"],
        unique=False,
        postgresql_where="client_fingerprint_hash IS NOT NULL",
    )
    op.execute(
        f"""
        CREATE FUNCTION {FUNCTION}
        RETURNS TABLE (searches_deleted bigint, fingerprints_erased bigint,
                       openings_deleted bigint)
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
        BEGIN
            DELETE FROM public.claim_query WHERE created_at < now() - interval '12 months';
            GET DIAGNOSTICS searches_deleted = ROW_COUNT;
            UPDATE public.claim_query SET client_fingerprint_hash = NULL
            WHERE client_fingerprint_hash IS NOT NULL
              AND created_at < now() - interval '30 days';
            GET DIAGNOSTICS fingerprints_erased = ROW_COUNT;
            DELETE FROM public.claim_stream_opening
            WHERE created_at < now() - interval '30 days';
            GET DIAGNOSTICS openings_deleted = ROW_COUNT;
            RETURN NEXT;
        END
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON claim_query FROM {ROLE}")
    op.execute(f"REVOKE UPDATE ON passage FROM {ROLE}")
    op.execute(f"GRANT UPDATE ({', '.join(PASSAGE_COLUMNS)}) ON passage TO {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ({', '.join(PASSAGE_COLUMNS)}) ON passage FROM {ROLE}")
    op.execute(f"GRANT UPDATE ON passage TO {ROLE}")
    op.execute(f"GRANT UPDATE, DELETE ON claim_query TO {ROLE}")
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.drop_index("ix_claim_query_created_at_with_fingerprint", table_name="claim_query")
    op.drop_index("ix_claim_stream_opening_created_at", table_name="claim_stream_opening")
