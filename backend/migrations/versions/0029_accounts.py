# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts: the links sent by mail, the sessions and the CGU accepted (roadmap S19, ADR-0032).

- ``login_link``: a link to sign up or to sign in, or a request for an address without an
  account (no link: it counts in the limits all the same). Only the SHA-256 of its token is
  kept. A sign-up carries the account to create until it is used: its address (encrypted with
  ``PAROLES_PII_KEY``), its handle and the CGU it accepts; then the account holds them and the
  link forgets the address and the handle. The rate limits count by the keyed hash of the client
  and of the address, with their indexes;
- ``user_session``: a signed-in browser, by the SHA-256 of the token its cookie holds;
- ``terms_acceptance``: a version of the CGU an account accepted, once per version.

The application role writes a link once, then only dates its use and forgets what it carried
(column grants); it only ends a session; it adds acceptances and changes none. It may delete the
links and the sessions of an account: deleting an account erases them in the same transaction.
The retention purge (migration 0030) deletes the expired ones.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
_NOW = sa.text("now()")


def _timestamp(name: str, *, nullable: bool, default: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=_NOW if default else None,
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "login_link",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("email_hash", sa.Text(), nullable=False),
        sa.Column("email_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("handle", sa.Text(), nullable=True),
        sa.Column("terms_version", sa.Text(), nullable=True),
        sa.Column("client_fingerprint_hash", sa.Text(), nullable=True),
        _timestamp("created_at", nullable=False, default=True),
        _timestamp("expires_at", nullable=False),
        _timestamp("used_at", nullable=True),
        sa.CheckConstraint(
            "purpose <> 'sign_up' OR (user_id IS NULL AND token_hash IS NOT NULL"
            " AND terms_version IS NOT NULL"
            " AND (used_at IS NOT NULL OR (email_encrypted IS NOT NULL AND handle IS NOT NULL)))",
            name=op.f("ck_login_link_sign_up_carries_its_account"),
        ),
        sa.CheckConstraint(
            "purpose <> 'login' OR ((user_id IS NULL) = (token_hash IS NULL)"
            " AND email_encrypted IS NULL AND handle IS NULL AND terms_version IS NULL)",
            name=op.f("ck_login_link_login_names_its_account"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_login_link_expires_after_creation")
        ),
        sa.CheckConstraint(
            "purpose IN ('sign_up', 'login')", name=op.f("ck_login_link_purpose_enum")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_login_link_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_login_link")),
    )
    op.create_index(
        op.f("uq_login_link_token_hash"),
        "login_link",
        ["token_hash"],
        unique=True,
        postgresql_where=sa.text("token_hash IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_login_link_client_fingerprint_hash_created_at"),
        "login_link",
        ["client_fingerprint_hash", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_login_link_email_hash_created_at"),
        "login_link",
        ["email_hash", "created_at"],
        unique=False,
    )
    op.create_index(op.f("ix_login_link_user_id"), "login_link", ["user_id"], unique=False)

    op.create_table(
        "user_session",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        _timestamp("created_at", nullable=False, default=True),
        _timestamp("expires_at", nullable=False),
        _timestamp("revoked_at", nullable=True),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_user_session_ends_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_user_session_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_session")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_user_session_token_hash")),
    )
    op.create_index(op.f("ix_user_session_user_id"), "user_session", ["user_id"], unique=False)

    op.create_table(
        "terms_acceptance",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        _timestamp("accepted_at", nullable=False),
        sa.CheckConstraint(
            "btrim(version) <> ''", name=op.f("ck_terms_acceptance_version_not_empty")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_terms_acceptance_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_terms_acceptance")),
        sa.UniqueConstraint("user_id", "version", name=op.f("uq_terms_acceptance_user_id_version")),
    )

    op.execute(f"GRANT SELECT, INSERT, DELETE ON login_link TO {ROLE}")
    op.execute(f"GRANT UPDATE (used_at, email_encrypted, handle) ON login_link TO {ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON user_session TO {ROLE}")
    op.execute(f"GRANT UPDATE (revoked_at) ON user_session TO {ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON terms_acceptance TO {ROLE}")


def downgrade() -> None:
    for table in ("terms_acceptance", "user_session", "login_link"):
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
    op.drop_table("terms_acceptance")
    op.drop_index(op.f("ix_user_session_user_id"), table_name="user_session")
    op.drop_table("user_session")
    op.drop_index(op.f("ix_login_link_user_id"), table_name="login_link")
    op.drop_index(op.f("ix_login_link_email_hash_created_at"), table_name="login_link")
    op.drop_index(op.f("ix_login_link_client_fingerprint_hash_created_at"), table_name="login_link")
    op.drop_index(op.f("uq_login_link_token_hash"), table_name="login_link")
    op.drop_table("login_link")
