# SPDX-License-Identifier: AGPL-3.0-or-later
"""Requests for a right of reply: what the database refuses, and the client's count (roadmap S15).

``right_of_reply`` exists since 0001 and is empty: nothing wrote it. Before ``POST /v1/replies``
does:

- a request is a legal record, so the database itself refuses one without its text or the name
  of who asks, in an unknown capacity (``requester_capacity`` is now a domain enum), or about
  anything but a statement that is named (a NULL kind of target is refused too);
- a reply is published with the time it was, and only then; a refusal holds its reason;
- the address of who asks is stored encrypted (``requester_email_encrypted``), and
  ``client_fingerprint_hash`` is all that is kept of the network address (a keyed hash): the
  rate limit counts a client's recent requests by it, with its index;
- the page of a statement reads its published replies by ``(target_type, target_id)``.

The application role keeps its rights on the table (read, insert, update; no delete): a
table-wide grant covers the new columns.

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | None = None
depends_on: str | None = None

TABLE = "right_of_reply"
CLIENT = "ix_right_of_reply_client_fingerprint_hash_received_at"
TARGET_INDEX = "ix_right_of_reply_target_type_target_id"
CHECKS = {
    "ck_right_of_reply_requester_capacity_enum": "requester_capacity IN ('person', 'representative')",
    "ck_right_of_reply_text_not_empty": "btrim(text) <> ''",
    "ck_right_of_reply_requester_name_not_empty": "btrim(requester_name) <> ''",
    "ck_right_of_reply_target_is_statement": (
        "target_type IS NOT NULL AND target_type = 'statement' AND target_id IS NOT NULL"
    ),
    "ck_right_of_reply_published_at_when_published": (
        "(status = 'published') = (published_at IS NOT NULL)"
    ),
    "ck_right_of_reply_refusal_reason_when_refused": (
        "status <> 'refused' OR refusal_reason IS NOT NULL"
    ),
}


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("requester_email_encrypted", sa.LargeBinary(), nullable=True))
    op.add_column(TABLE, sa.Column("client_fingerprint_hash", sa.Text(), nullable=True))
    op.create_index(op.f(CLIENT), TABLE, ["client_fingerprint_hash", "received_at"], unique=False)
    op.create_index(op.f(TARGET_INDEX), TABLE, ["target_type", "target_id"], unique=False)
    for name, condition in CHECKS.items():
        op.create_check_constraint(op.f(name), TABLE, condition)


def downgrade() -> None:
    for name in reversed(CHECKS):
        op.drop_constraint(op.f(name), TABLE, type_="check")
    op.drop_index(op.f(TARGET_INDEX), table_name=TABLE)
    op.drop_index(op.f(CLIENT), table_name=TABLE)
    op.drop_column(TABLE, "client_fingerprint_hash")
    op.drop_column(TABLE, "requester_email_encrypted")
