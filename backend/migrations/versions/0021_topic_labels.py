# SPDX-License-Identifier: AGPL-3.0-or-later
"""Theme labels of passages: their method, their mark and their rights (roadmap S14).

``topic`` and ``passage_topic`` exist since 0001 and are empty. Before anything writes them:

- ``topic_method`` says what a ``method_version`` means: the taxonomy, the embedding model, the
  threshold, the margin and the arbiter (an LLM), if any. Written once per method, never
  changed; ``passage_topic.method_version`` now refers to it.
- ``passage.topics_examined_by`` names the method that last examined a passage for themes. A
  passage without any theme has no label: without the mark it would be examined at every run.
  A passage a new cut creates has no mark, so it is examined in turn.
- Both references are indexed, as every foreign key is.
- ``passage_topic.arbitrated`` tells the labels an arbiter decided from those similarity alone
  gave.
- The application role may delete labels (a passage is labelled again when the method changes)
  and write the mark, the only new column of ``passage`` it may update; it adds and reads
  methods, never changes them.
- ``llm_usage.purpose`` takes ``topics``: an arbiter's calls are in the ledger of spending.

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "paroles_app"
PURPOSE = "ck_llm_usage_purpose_enum"
METHOD_OF_LABEL = "fk_passage_topic_method_version_topic_method"
METHOD_OF_PASSAGE = "fk_passage_topics_examined_by_topic_method"


def upgrade() -> None:
    op.create_table(
        "topic_method",
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("taxonomy_version", sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column("threshold", sa.Double(), nullable=False),
        sa.Column("margin", sa.Double(), nullable=False),
        sa.Column("arbiter_engine", sa.Text(), nullable=True),
        sa.Column("arbiter_engine_version", sa.Text(), nullable=True),
        sa.Column("arbiter_prompt_version", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(version) <> ''", name=op.f("ck_topic_method_version_not_empty")),
        sa.CheckConstraint(
            "btrim(taxonomy_version) <> ''",
            name=op.f("ck_topic_method_taxonomy_version_not_empty"),
        ),
        sa.CheckConstraint(
            "btrim(embedding_model) <> ''", name=op.f("ck_topic_method_embedding_model_not_empty")
        ),
        sa.CheckConstraint(
            "threshold BETWEEN -1 AND 1 AND margin BETWEEN 0 AND 1",
            name=op.f("ck_topic_method_bounds"),
        ),
        sa.CheckConstraint(
            "(margin > 0) = (arbiter_engine IS NOT NULL)"
            " AND (arbiter_engine IS NULL) = (arbiter_engine_version IS NULL)"
            " AND (arbiter_engine IS NULL) = (arbiter_prompt_version IS NULL)",
            name=op.f("ck_topic_method_arbiter_with_margin"),
        ),
        sa.PrimaryKeyConstraint("version", name=op.f("pk_topic_method")),
    )
    op.execute(f"GRANT SELECT, INSERT ON topic_method TO {ROLE}")

    # Both tables hold no label and no mark yet: the new keys have nothing to check.
    op.add_column(
        "passage_topic",
        sa.Column("arbitrated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_foreign_key(
        op.f(METHOD_OF_LABEL), "passage_topic", "topic_method", ["method_version"], ["version"]
    )
    op.create_index(
        op.f("ix_passage_topic_method_version"), "passage_topic", ["method_version"], unique=False
    )
    op.execute(f"GRANT DELETE ON passage_topic TO {ROLE}")

    op.add_column("passage", sa.Column("topics_examined_by", sa.Text(), nullable=True))
    op.create_foreign_key(
        op.f(METHOD_OF_PASSAGE), "passage", "topic_method", ["topics_examined_by"], ["version"]
    )
    op.create_index(
        op.f("ix_passage_topics_examined_by"), "passage", ["topics_examined_by"], unique=False
    )
    op.execute(f"GRANT UPDATE (topics_examined_by) ON passage TO {ROLE}")

    op.drop_constraint(op.f(PURPOSE), "llm_usage", type_="check")
    op.create_check_constraint(
        op.f(PURPOSE), "llm_usage", "purpose IN ('stance', 'summary', 'topics')"
    )


def downgrade() -> None:
    # The ledger is never rewritten: with topics rows in it, restoring the check fails.
    op.drop_constraint(op.f(PURPOSE), "llm_usage", type_="check")
    op.create_check_constraint(op.f(PURPOSE), "llm_usage", "purpose IN ('stance', 'summary')")

    op.execute(f"REVOKE UPDATE (topics_examined_by) ON passage FROM {ROLE}")
    op.drop_index(op.f("ix_passage_topics_examined_by"), table_name="passage")
    op.drop_constraint(op.f(METHOD_OF_PASSAGE), "passage", type_="foreignkey")
    op.drop_column("passage", "topics_examined_by")

    op.execute(f"REVOKE DELETE ON passage_topic FROM {ROLE}")
    op.drop_index(op.f("ix_passage_topic_method_version"), table_name="passage_topic")
    op.drop_constraint(op.f(METHOD_OF_LABEL), "passage_topic", type_="foreignkey")
    op.drop_column("passage_topic", "arbitrated")

    op.execute(f"REVOKE ALL ON topic_method FROM {ROLE}")
    op.drop_table("topic_method")
