# SPDX-License-Identifier: AGPL-3.0-or-later
"""One vector index, one embedding model (roadmap S07, ADR-0013).

`embedding_index` holds at most one row: the model whose vectors fill `passage.embedding`. A
foreign key from `passage.embedding_model` makes the database refuse a vector of any other model,
and refuse to change the model while a vector of the old one is left: replacing the model clears
every vector first. The HNSW index on `passage.embedding` then never mixes two models.

The application role reads and writes the row (it switches models by updating it); it never
deletes it.

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"


def upgrade() -> None:
    op.create_table(
        "embedding_index",
        sa.Column("id", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("model_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_embedding_index_single_row")),
        sa.CheckConstraint(
            "btrim(model_id) <> ''", name=op.f("ck_embedding_index_model_id_not_empty")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embedding_index")),
        sa.UniqueConstraint("model_id", name=op.f("uq_embedding_index_model_id")),
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON embedding_index TO {ROLE}")
    # Earlier versions never wrote vectors; a stray one would break the new foreign key.
    op.execute(
        "UPDATE passage SET embedding = NULL, embedding_model = NULL "
        "WHERE embedding_model IS NOT NULL"
    )
    op.create_foreign_key(
        op.f("fk_passage_embedding_model_embedding_index"),
        "passage",
        "embedding_index",
        ["embedding_model"],
        ["model_id"],
    )
    op.create_index(op.f("ix_passage_embedding_model"), "passage", ["embedding_model"])
    op.create_index(
        "ix_passage_embedding",
        "passage",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "halfvec_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_passage_embedding", table_name="passage", postgresql_using="hnsw")
    op.drop_index(op.f("ix_passage_embedding_model"), table_name="passage")
    op.drop_constraint(
        op.f("fk_passage_embedding_model_embedding_index"), "passage", type_="foreignkey"
    )
    op.drop_table("embedding_index")
