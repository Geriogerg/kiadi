# SPDX-License-Identifier: AGPL-3.0-or-later
"""Application role with least privilege; append-only history and audit.

The API and the worker connect as ``paroles_app`` (when PAROLES_APP_DATABASE_URL is set), not
as the owner that runs migrations. The role is created without a password and without the
right to log in: an operator enables it once, outside version control:

    ALTER ROLE paroles_app LOGIN PASSWORD '...';

Every later migration that creates a table must grant the role its privileges on it
(a test fails otherwise).

Creating the role needs the CREATEROLE privilege. Where the migration user lacks it (some
managed PostgreSQL offers), create the role by hand first: `CREATE ROLE paroles_app NOLOGIN;`.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
# History and audit can be added to and read, never rewritten.
APPEND_ONLY = "revision, audit_event"
# Tables with a planned purge (retention of search logs, finished pipeline steps).
DELETABLE = "claim_query, pipeline_step"


def upgrade() -> None:
    # Roles belong to the whole server, not to one database: create it only if it is missing.
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN
                CREATE ROLE {ROLE} NOLOGIN;
            ELSIF EXISTS (
                SELECT FROM pg_roles
                WHERE rolname = '{ROLE}'
                  AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls)
            ) THEN
                RAISE EXCEPTION 'role {ROLE} already exists with elevated attributes';
            END IF;
        END
        $$
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO {ROLE}")
    op.execute(f"GRANT DELETE ON {DELETABLE} TO {ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {APPEND_ONLY} FROM {ROLE}")
    # The application reads the schema version but never changes it.
    op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON alembic_version FROM {ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {ROLE}")
    # The role itself is kept: it may be used by other databases of the same server.
