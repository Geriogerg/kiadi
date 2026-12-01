# SPDX-License-Identifier: AGPL-3.0-or-later
"""Initial schema: every table of docs/03-architecture.md sections 3.4 and 3.7.

Generated from the ORM models, then completed by hand (extensions, full-text configuration).
The HNSW index on passage.embedding is created in S07, once the embedder is chosen.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import HALFVEC
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    # pg_trgm: fuzzy search on person names and aliases (indexes come with the person search).
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # French full-text search that ignores accents: "elysee" finds "Élysée".
    op.execute("CREATE TEXT SEARCH CONFIGURATION paroles_fr (COPY = french)")
    op.execute(
        "ALTER TEXT SEARCH CONFIGURATION paroles_fr "
        "ALTER MAPPING FOR hword, hword_part, word WITH unaccent, french_stem"
    )
    op.create_table(
        "app_user",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("handle", sa.Text(), nullable=False),
        sa.Column("email_hash", sa.Text(), nullable=True),
        sa.Column("email_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column(
            "roles", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("public_profile", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(kind = 'bot') = (left(handle, 4) = 'bot:')", name=op.f("ck_app_user_bot_prefix")
        ),
        sa.CheckConstraint(
            "handle ~ '^(bot:)?[a-z0-9][a-z0-9_-]{1,30}$'", name=op.f("ck_app_user_handle_format")
        ),
        sa.CheckConstraint("kind IN ('human', 'bot', 'admin')", name=op.f("ck_app_user_kind_enum")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_user")),
        sa.UniqueConstraint("handle", name=op.f("uq_app_user_handle")),
    )
    op.create_index(
        "uq_app_user_email_hash",
        "app_user",
        ["email_hash"],
        unique=True,
        postgresql_where=sa.text("email_hash IS NOT NULL"),
    )
    op.create_table(
        "ingestion_run",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("code_version", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "stats",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_run")),
    )
    op.create_table(
        "pipeline_step",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("step", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pipeline_step")),
        sa.UniqueConstraint(
            "entity_type",
            "entity_id",
            "step",
            name=op.f("uq_pipeline_step_entity_type_entity_id_step"),
        ),
    )
    op.create_table(
        "publisher",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("domain", sa.Text(), nullable=False),
        sa.Column("wikidata_qid", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("trust_tier", sa.Text(), nullable=False),
        sa.Column(
            "allowlisted_for_av", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('official', 'parliament', 'media', 'podcast', 'social_platform', 'other')",
            name=op.f("ck_publisher_kind_enum"),
        ),
        sa.CheckConstraint(
            "trust_tier IN ('official', 'identified_media', 'unverified')",
            name=op.f("ck_publisher_trust_tier_enum"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publisher")),
        sa.UniqueConstraint("domain", name=op.f("uq_publisher_domain")),
    )
    op.create_table(
        "report",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("reporter_name", sa.Text(), nullable=True),
        sa.Column("reporter_email_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column(
            "good_faith_declared", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('defamation', 'wrong_attribution', 'out_of_context', 'not_a_quote', 'privacy', 'private_person', 'fake_or_deepfake', 'copyright', 'other_illegal', 'other')",
            name=op.f("ck_report_category_enum"),
        ),
        sa.CheckConstraint(
            "status IN ('received', 'acknowledged', 'in_review', 'actioned', 'rejected')",
            name=op.f("ck_report_status_enum"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report")),
    )
    op.create_index(op.f("ix_report_status"), "report", ["status"], unique=False)
    op.create_index(
        "ix_report_target_type_target_id", "report", ["target_type", "target_id"], unique=False
    )
    op.create_table(
        "scoring_run",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("algo_version", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "stats",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scoring_run")),
    )
    op.create_table(
        "topic",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("label_fr", sa.Text(), nullable=False),
        sa.Column("definition_fr", sa.Text(), nullable=True),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("taxonomy_version", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["topic.id"], name=op.f("fk_topic_parent_id_topic")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topic")),
        sa.UniqueConstraint("slug", name=op.f("uq_topic_slug")),
    )
    op.create_index(op.f("ix_topic_parent_id"), "topic", ["parent_id"], unique=False)
    op.create_table(
        "audit_event",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["app_user.id"], name=op.f("fk_audit_event_actor_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_event")),
    )
    op.create_index(op.f("ix_audit_event_actor_id"), "audit_event", ["actor_id"], unique=False)
    op.create_table(
        "contribution",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("contributor_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "payload_schema_version", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('add_person', 'add_source', 'add_statement', 'correct_statement', 'fix_attribution', 'add_context')",
            name=op.f("ck_contribution_kind_enum"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('correct_statement', 'fix_attribution', 'add_context') OR target_id IS NOT NULL",
            name=op.f("ck_contribution_target_required"),
        ),
        sa.CheckConstraint(
            "status IN ('submitted', 'auto_checking', 'auto_rejected', 'awaiting_review', 'published', 'rejected', 'under_dispute', 'hidden_moderated', 'withdrawn')",
            name=op.f("ck_contribution_status_enum"),
        ),
        sa.CheckConstraint(
            "(target_type IS NULL) = (target_id IS NULL)", name=op.f("ck_contribution_target_pair")
        ),
        sa.CheckConstraint(
            "payload_schema_version >= 1", name=op.f("ck_contribution_payload_schema_version")
        ),
        sa.ForeignKeyConstraint(
            ["contributor_id"],
            ["app_user.id"],
            name=op.f("fk_contribution_contributor_id_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contribution")),
    )
    op.create_index(
        op.f("ix_contribution_contributor_id"), "contribution", ["contributor_id"], unique=False
    )
    op.create_index(op.f("ix_contribution_status"), "contribution", ["status"], unique=False)
    op.create_table(
        "moderation_action",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=True),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("facts_and_circumstances", sa.Text(), nullable=False),
        sa.Column("legal_or_policy_ground", sa.Text(), nullable=False),
        sa.Column("automated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "action IN ('hide', 'restore', 'remove_legal', 'relabel', 'correct_attribution')",
            name=op.f("ck_moderation_action_action_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name=op.f("fk_moderation_action_decided_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["report_id"], ["report.id"], name=op.f("fk_moderation_action_report_id_report")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_moderation_action")),
    )
    op.create_index(
        op.f("ix_moderation_action_decided_by"), "moderation_action", ["decided_by"], unique=False
    )
    op.create_index(
        op.f("ix_moderation_action_report_id"), "moderation_action", ["report_id"], unique=False
    )
    op.create_index(
        "ix_moderation_action_target_type_target_id",
        "moderation_action",
        ["target_type", "target_id"],
        unique=False,
    )
    op.create_table(
        "person",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("wikidata_qid", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column(
            "aliases", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("an_actor_ref", sa.Text(), nullable=True),
        sa.Column("senat_ref", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("is_in_mvp_scope", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("layer", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column(
            "country_codes",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "languages", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("public_figure_basis", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "btrim(display_name) <> ''", name=op.f("ck_person_display_name_not_empty")
        ),
        sa.CheckConstraint(
            "kind IN ('politician', 'scientist', 'intellectual', 'other')",
            name=op.f("ck_person_kind_enum"),
        ),
        sa.CheckConstraint("layer IN ('curated', 'community')", name=op.f("ck_person_layer_enum")),
        sa.CheckConstraint(
            "status IN ('active', 'proposed', 'rejected')", name=op.f("ck_person_status_enum")
        ),
        sa.CheckConstraint(
            "wikidata_qid IS NOT NULL OR status = 'proposed'",
            name=op.f("ck_person_qid_unless_proposed"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_person_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_person")),
        sa.UniqueConstraint("an_actor_ref", name=op.f("uq_person_an_actor_ref")),
        sa.UniqueConstraint("senat_ref", name=op.f("uq_person_senat_ref")),
        sa.UniqueConstraint("wikidata_qid", name=op.f("uq_person_wikidata_qid")),
    )
    op.create_index(op.f("ix_person_created_by"), "person", ["created_by"], unique=False)
    op.create_table(
        "rater_factor",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("scoring_run_id", sa.Uuid(), nullable=False),
        sa.Column("intercept", sa.Double(), nullable=False),
        sa.Column("factor", sa.Double(), nullable=False),
        sa.ForeignKeyConstraint(
            ["scoring_run_id"],
            ["scoring_run.id"],
            name=op.f("fk_rater_factor_scoring_run_id_scoring_run"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_rater_factor_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("user_id", "scoring_run_id", name=op.f("pk_rater_factor")),
    )
    op.create_index(
        op.f("ix_rater_factor_scoring_run_id"), "rater_factor", ["scoring_run_id"], unique=False
    )
    op.create_table(
        "raw_document",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("ingestion_run_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["ingestion_run_id"],
            ["ingestion_run.id"],
            name=op.f("fk_raw_document_ingestion_run_id_ingestion_run"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_raw_document")),
    )
    op.create_index(
        op.f("ix_raw_document_ingestion_run_id"), "raw_document", ["ingestion_run_id"], unique=False
    )
    op.create_table(
        "reputation",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("contributor_score", sa.Double(), nullable=True),
        sa.Column("rater_helpfulness", sa.Double(), nullable=True),
        sa.Column(
            "privileges",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_reputation_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_reputation")),
    )
    op.create_table(
        "source",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("publisher_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("language", sa.Text(), server_default="fr", nullable=False),
        sa.Column("license", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("layer", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "canonical_url ~ '^https?://[^/]+'", name=op.f("ck_source_canonical_url_http")
        ),
        sa.CheckConstraint(
            "kind IN ('speech_text', 'parliament_record', 'audio', 'video', 'press_article', 'social_post')",
            name=op.f("ck_source_kind_enum"),
        ),
        sa.CheckConstraint("layer IN ('curated', 'community')", name=op.f("ck_source_layer_enum")),
        sa.CheckConstraint(
            "origin IN ('bulk_import', 'contribution')", name=op.f("ck_source_origin_enum")
        ),
        sa.ForeignKeyConstraint(
            ["publisher_id"], ["publisher.id"], name=op.f("fk_source_publisher_id_publisher")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source")),
        sa.UniqueConstraint("kind", "external_id", name=op.f("uq_source_kind_external_id")),
    )
    op.create_index(op.f("ix_source_canonical_url"), "source", ["canonical_url"], unique=False)
    op.create_index(op.f("ix_source_publisher_id"), "source", ["publisher_id"], unique=False)
    op.create_table(
        "claim_query",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("hypothesis_raw", sa.Text(), nullable=False),
        sa.Column("hypothesis_norm", sa.Text(), nullable=False),
        sa.Column("hypothesis_hash", sa.Text(), nullable=False),
        sa.Column(
            "method_version",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("client_fingerprint_hash", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_claim_query_person_id_person")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_query")),
    )
    op.create_index("ix_claim_query_created_at", "claim_query", ["created_at"], unique=False)
    op.create_index(
        "ix_claim_query_person_id_hypothesis_hash",
        "claim_query",
        ["person_id", "hypothesis_hash"],
        unique=False,
    )
    op.create_table(
        "context_turn",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("speaker_raw", sa.Text(), nullable=True),
        sa.Column("person_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("start_ms", sa.Integer(), nullable=True),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "role IN ('subject', 'interviewer', 'other_guest', 'unknown')",
            name=op.f("ck_context_turn_role_enum"),
        ),
        sa.CheckConstraint(
            "((char_start IS NULL AND char_end IS NULL) OR (char_start IS NOT NULL AND char_end IS NOT NULL AND char_start >= 0 AND char_start < char_end))",
            name=op.f("ck_context_turn_char_span"),
        ),
        sa.CheckConstraint(
            "((start_ms IS NULL AND end_ms IS NULL) OR (start_ms IS NOT NULL AND end_ms IS NOT NULL AND start_ms >= 0 AND start_ms < end_ms))",
            name=op.f("ck_context_turn_ms_span"),
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_context_turn_person_id_person")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["source.id"], name=op.f("fk_context_turn_source_id_source")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_context_turn")),
        sa.UniqueConstraint("source_id", "ordinal", name=op.f("uq_context_turn_source_id_ordinal")),
    )
    op.create_index(op.f("ix_context_turn_person_id"), "context_turn", ["person_id"], unique=False)
    op.create_table(
        "contribution_score",
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("scoring_run_id", sa.Uuid(), nullable=False),
        sa.Column("intercept", sa.Double(), nullable=False),
        sa.Column("factor", sa.Double(), nullable=False),
        sa.Column("status_proposed", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_contribution_score_contribution_id_contribution"),
        ),
        sa.ForeignKeyConstraint(
            ["scoring_run_id"],
            ["scoring_run.id"],
            name=op.f("fk_contribution_score_scoring_run_id_scoring_run"),
        ),
        sa.PrimaryKeyConstraint(
            "contribution_id", "scoring_run_id", name=op.f("pk_contribution_score")
        ),
    )
    op.create_index(
        op.f("ix_contribution_score_scoring_run_id"),
        "contribution_score",
        ["scoring_run_id"],
        unique=False,
    )
    op.create_table(
        "person_affiliation",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("org_wikidata_qid", sa.Text(), nullable=True),
        sa.Column("org_label", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("source", sa.Text(), server_default="wikidata", nullable=False),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_person_affiliation_person_id_person")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_person_affiliation")),
    )
    op.create_index(
        op.f("ix_person_affiliation_person_id"), "person_affiliation", ["person_id"], unique=False
    )
    op.create_table(
        "review_vote",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("voter_id", sa.Uuid(), nullable=False),
        sa.Column("helpful", sa.Boolean(), nullable=False),
        sa.Column(
            "reasons", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_review_vote_contribution_id_contribution"),
        ),
        sa.ForeignKeyConstraint(
            ["voter_id"], ["app_user.id"], name=op.f("fk_review_vote_voter_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_vote")),
        sa.UniqueConstraint(
            "contribution_id", "voter_id", name=op.f("uq_review_vote_contribution_id_voter_id")
        ),
    )
    op.create_index(op.f("ix_review_vote_voter_id"), "review_vote", ["voter_id"], unique=False)
    op.create_table(
        "revision",
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(reason) <> ''", name=op.f("ck_revision_reason_not_empty")),
        sa.CheckConstraint(
            "entity_type IN ('person', 'publisher', 'source', 'statement', 'speaker_attribution')",
            name=op.f("ck_revision_entity_type_versioned"),
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_revision_revision_number")),
        sa.ForeignKeyConstraint(
            ["author_id"], ["app_user.id"], name=op.f("fk_revision_author_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_revision_contribution_id_contribution"),
        ),
        sa.PrimaryKeyConstraint("entity_type", "entity_id", "revision", name=op.f("pk_revision")),
    )
    op.create_index(op.f("ix_revision_author_id"), "revision", ["author_id"], unique=False)
    op.create_index(
        op.f("ix_revision_contribution_id"), "revision", ["contribution_id"], unique=False
    )
    op.create_table(
        "right_of_reply",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("requester_name", sa.Text(), nullable=False),
        sa.Column("requester_capacity", sa.Text(), nullable=False),
        sa.Column(
            "identity_check",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refusal_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('received', 'verified', 'published', 'refused')",
            name=op.f("ck_right_of_reply_status_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_right_of_reply_person_id_person")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_right_of_reply")),
    )
    op.create_index(
        op.f("ix_right_of_reply_person_id"), "right_of_reply", ["person_id"], unique=False
    )
    op.create_table(
        "source_archive",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("archive_url", sa.Text(), nullable=True),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "provider IN ('wayback', 'internal_snapshot')",
            name=op.f("ck_source_archive_provider_enum"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'ok', 'failed')", name=op.f("ck_source_archive_status_enum")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["source.id"], name=op.f("fk_source_archive_source_id_source")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_archive")),
    )
    op.create_index(
        op.f("ix_source_archive_source_id"), "source_archive", ["source_id"], unique=False
    )
    op.create_table(
        "statement",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("start_ms", sa.Integer(), nullable=True),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.Column("spoken_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_direct_quote", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("attribution_confidence", sa.Double(), nullable=True),
        sa.Column("verification_level", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False),
        sa.Column("layer", sa.Text(), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("contributor_id", sa.Uuid(), nullable=True),
        sa.Column("current_revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.CheckConstraint("btrim(text) <> ''", name=op.f("ck_statement_text_not_empty")),
        sa.CheckConstraint(
            "layer <> 'community' OR contributor_id IS NOT NULL",
            name=op.f("ck_statement_community_contributor"),
        ),
        sa.CheckConstraint(
            "layer IN ('curated', 'community')", name=op.f("ck_statement_layer_enum")
        ),
        sa.CheckConstraint(
            "verification_level IN ('official', 'auto_verified', 'quote_found_unrated_source', 'unverifiable', 'human_verified', 'pending', 'rejected')",
            name=op.f("ck_statement_verification_level_enum"),
        ),
        sa.CheckConstraint(
            "visibility <> 'public' OR verification_level NOT IN ('pending', 'rejected')",
            name=op.f("ck_statement_never_public_unverified"),
        ),
        sa.CheckConstraint(
            "visibility IN ('public', 'hidden_pending', 'hidden_moderated', 'removed_legal')",
            name=op.f("ck_statement_visibility_enum"),
        ),
        sa.CheckConstraint(
            "((char_start IS NULL AND char_end IS NULL) OR (char_start IS NOT NULL AND char_end IS NOT NULL AND char_start >= 0 AND char_start < char_end))",
            name=op.f("ck_statement_char_span"),
        ),
        sa.CheckConstraint(
            "((start_ms IS NULL AND end_ms IS NULL) OR (start_ms IS NOT NULL AND end_ms IS NOT NULL AND start_ms >= 0 AND start_ms < end_ms))",
            name=op.f("ck_statement_ms_span"),
        ),
        sa.CheckConstraint(
            "attribution_confidence IS NULL OR (attribution_confidence >= 0 AND attribution_confidence <= 1)",
            name=op.f("ck_statement_attribution_confidence_ratio"),
        ),
        sa.CheckConstraint("current_revision >= 1", name=op.f("ck_statement_current_revision")),
        sa.CheckConstraint("is_direct_quote", name=op.f("ck_statement_is_direct_quote")),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_statement_contribution_id_contribution"),
        ),
        sa.ForeignKeyConstraint(
            ["contributor_id"], ["app_user.id"], name=op.f("fk_statement_contributor_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_statement_person_id_person")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["source.id"], name=op.f("fk_statement_source_id_source")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_statement")),
        sa.UniqueConstraint(
            "id",
            "person_id",
            "layer",
            "verification_level",
            "visibility",
            name=op.f("uq_statement_id_person_id_layer_verification_level_visibility"),
        ),
    )
    op.create_index(
        op.f("ix_statement_contribution_id"), "statement", ["contribution_id"], unique=False
    )
    op.create_index(
        op.f("ix_statement_contributor_id"), "statement", ["contributor_id"], unique=False
    )
    op.create_index(
        "ix_statement_person_id_spoken_at",
        "statement",
        ["person_id", sa.literal_column("spoken_at DESC"), "id"],
        unique=False,
    )
    op.create_index(op.f("ix_statement_source_id"), "statement", ["source_id"], unique=False)
    op.create_table(
        "transcript",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("diarization_engine", sa.Text(), nullable=True),
        sa.Column("diarization_engine_version", sa.Text(), nullable=True),
        sa.Column(
            "raw",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(engine) <> ''", name=op.f("ck_transcript_engine_not_empty")),
        sa.CheckConstraint(
            "btrim(engine_version) <> ''", name=op.f("ck_transcript_engine_version_not_empty")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["source.id"], name=op.f("fk_transcript_source_id_source")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcript")),
    )
    op.create_index(op.f("ix_transcript_source_id"), "transcript", ["source_id"], unique=False)
    op.create_table(
        "verification_check",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("score", sa.Double(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "btrim(engine) <> ''", name=op.f("ck_verification_check_engine_not_empty")
        ),
        sa.CheckConstraint(
            "btrim(engine_version) <> ''",
            name=op.f("ck_verification_check_engine_version_not_empty"),
        ),
        sa.CheckConstraint(
            "kind IN ('schema_valid', 'url_reachable', 'text_match', 'asr_match', 'archive_created', 'duplicate', 'publisher_allowlist', 'speaker_identity', 'public_figure')",
            name=op.f("ck_verification_check_kind_enum"),
        ),
        sa.CheckConstraint(
            "result IN ('pass', 'fail', 'needs_review', 'error')",
            name=op.f("ck_verification_check_result_enum"),
        ),
        sa.CheckConstraint(
            "score IS NULL OR (score >= 0 AND score <= 1)",
            name=op.f("ck_verification_check_score_ratio"),
        ),
        sa.ForeignKeyConstraint(
            ["contribution_id"],
            ["contribution.id"],
            name=op.f("fk_verification_check_contribution_id_contribution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_verification_check")),
    )
    op.create_index(
        op.f("ix_verification_check_contribution_id"),
        "verification_check",
        ["contribution_id"],
        unique=False,
    )
    op.create_table(
        "passage",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("statement_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("start_ms", sa.Integer(), nullable=True),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.Column("prev_passage_id", sa.Uuid(), nullable=True),
        sa.Column("next_passage_id", sa.Uuid(), nullable=True),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed(
                "CASE WHEN language = 'fr' OR left(language, 3) = 'fr-' THEN to_tsvector('paroles_fr'::regconfig, text) ELSE to_tsvector('simple'::regconfig, text) END",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("embedding", HALFVEC(dim=1024), nullable=True),
        sa.Column("embedding_model", sa.Text(), nullable=True),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("layer", sa.Text(), nullable=False),
        sa.Column("verification_level", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False),
        sa.Column(
            "is_searchable",
            sa.Boolean(),
            sa.Computed("visibility = 'public'", persisted=True),
            nullable=False,
        ),
        sa.Column("spoken_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("btrim(text) <> ''", name=op.f("ck_passage_text_not_empty")),
        sa.CheckConstraint("layer IN ('curated', 'community')", name=op.f("ck_passage_layer_enum")),
        sa.CheckConstraint(
            "verification_level IN ('official', 'auto_verified', 'quote_found_unrated_source', 'unverifiable', 'human_verified', 'pending', 'rejected')",
            name=op.f("ck_passage_verification_level_enum"),
        ),
        sa.CheckConstraint(
            "visibility <> 'public' OR verification_level NOT IN ('pending', 'rejected')",
            name=op.f("ck_passage_never_public_unverified"),
        ),
        sa.CheckConstraint(
            "visibility IN ('public', 'hidden_pending', 'hidden_moderated', 'removed_legal')",
            name=op.f("ck_passage_visibility_enum"),
        ),
        sa.CheckConstraint(
            "((char_start IS NULL AND char_end IS NULL) OR (char_start IS NOT NULL AND char_end IS NOT NULL AND char_start >= 0 AND char_start < char_end))",
            name=op.f("ck_passage_char_span"),
        ),
        sa.CheckConstraint(
            "((start_ms IS NULL AND end_ms IS NULL) OR (start_ms IS NOT NULL AND end_ms IS NOT NULL AND start_ms >= 0 AND start_ms < end_ms))",
            name=op.f("ck_passage_ms_span"),
        ),
        sa.CheckConstraint(
            "(embedding IS NULL) = (embedding_model IS NULL)",
            name=op.f("ck_passage_embedding_names_its_model"),
        ),
        sa.CheckConstraint("ordinal >= 0", name=op.f("ck_passage_ordinal")),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_passage_person_id_person")
        ),
        sa.ForeignKeyConstraint(
            ["statement_id", "person_id", "layer", "verification_level", "visibility"],
            [
                "statement.id",
                "statement.person_id",
                "statement.layer",
                "statement.verification_level",
                "statement.visibility",
            ],
            name=op.f("fk_passage_statement_id_statement"),
            onupdate="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_passage")),
        sa.UniqueConstraint(
            "statement_id", "ordinal", name=op.f("uq_passage_statement_id_ordinal")
        ),
    )
    op.create_index(
        "ix_passage_person_id_spoken_at", "passage", ["person_id", "spoken_at"], unique=False
    )
    op.create_index("ix_passage_tsv", "passage", ["tsv"], unique=False, postgresql_using="gin")
    op.create_table(
        "speaker_attribution",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("transcript_id", sa.Uuid(), nullable=False),
        sa.Column("speaker_label", sa.Text(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=True),
        sa.Column("engine_version", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Double(), nullable=True),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("validated_by", sa.Uuid(), nullable=True),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "method IN ('manual', 'metadata') OR (btrim(engine) <> '' AND btrim(engine_version) <> '')",
            name=op.f("ck_speaker_attribution_engine_for_ml_methods"),
        ),
        sa.CheckConstraint(
            "method IN ('text_cues', 'voiceprint', 'metadata', 'manual')",
            name=op.f("ck_speaker_attribution_method_enum"),
        ),
        sa.CheckConstraint(
            "role IN ('subject', 'interviewer', 'other_guest', 'unknown')",
            name=op.f("ck_speaker_attribution_role_enum"),
        ),
        sa.CheckConstraint(
            "status <> 'validated' OR (validated_by IS NOT NULL AND validated_at IS NOT NULL)",
            name=op.f("ck_speaker_attribution_validated_by_someone"),
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'validated', 'rejected')",
            name=op.f("ck_speaker_attribution_status_enum"),
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name=op.f("ck_speaker_attribution_confidence_ratio"),
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_speaker_attribution_person_id_person")
        ),
        sa.ForeignKeyConstraint(
            ["transcript_id"],
            ["transcript.id"],
            name=op.f("fk_speaker_attribution_transcript_id_transcript"),
        ),
        sa.ForeignKeyConstraint(
            ["validated_by"],
            ["app_user.id"],
            name=op.f("fk_speaker_attribution_validated_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_speaker_attribution")),
    )
    op.create_index(
        op.f("ix_speaker_attribution_person_id"), "speaker_attribution", ["person_id"], unique=False
    )
    op.create_index(
        op.f("ix_speaker_attribution_transcript_id"),
        "speaker_attribution",
        ["transcript_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_speaker_attribution_validated_by"),
        "speaker_attribution",
        ["validated_by"],
        unique=False,
    )
    op.create_table(
        "transcript_segment",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("transcript_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("speaker_label", sa.Text(), nullable=True),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "start_ms >= 0 AND start_ms < end_ms", name=op.f("ck_transcript_segment_ms_span")
        ),
        sa.ForeignKeyConstraint(
            ["transcript_id"],
            ["transcript.id"],
            name=op.f("fk_transcript_segment_transcript_id_transcript"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcript_segment")),
        sa.UniqueConstraint(
            "transcript_id", "ordinal", name=op.f("uq_transcript_segment_transcript_id_ordinal")
        ),
    )
    op.create_table(
        "passage_topic",
        sa.Column("passage_id", sa.Uuid(), nullable=False),
        sa.Column("topic_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Double(), nullable=False),
        sa.Column("method_version", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["passage_id"], ["passage.id"], name=op.f("fk_passage_topic_passage_id_passage")
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["topic.id"], name=op.f("fk_passage_topic_topic_id_topic")
        ),
        sa.PrimaryKeyConstraint("passage_id", "topic_id", name=op.f("pk_passage_topic")),
    )
    op.create_index(
        "ix_passage_topic_topic_id_passage_id",
        "passage_topic",
        ["topic_id", "passage_id"],
        unique=False,
    )
    op.create_table(
        "stance_judgment",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("passage_id", sa.Uuid(), nullable=False),
        sa.Column("hypothesis_hash", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column(
            "flags", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("confidence", sa.Double(), nullable=True),
        sa.Column("evidence_char_start", sa.Integer(), nullable=True),
        sa.Column("evidence_char_end", sa.Integer(), nullable=True),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(engine) <> ''", name=op.f("ck_stance_judgment_engine_not_empty")),
        sa.CheckConstraint(
            "btrim(engine_version) <> ''", name=op.f("ck_stance_judgment_engine_version_not_empty")
        ),
        sa.CheckConstraint(
            "btrim(prompt_version) <> ''", name=op.f("ck_stance_judgment_prompt_version_not_empty")
        ),
        sa.CheckConstraint(
            "flags <@ ARRAY['reported_speech', 'irony_suspected', 'conditional', 'question', 'negation_scope']::text[]",
            name=op.f("ck_stance_judgment_flags_enum"),
        ),
        sa.CheckConstraint(
            "label IN ('supports', 'contradicts', 'nuanced', 'off_topic')",
            name=op.f("ck_stance_judgment_label_enum"),
        ),
        sa.CheckConstraint(
            "((evidence_char_start IS NULL AND evidence_char_end IS NULL) OR (evidence_char_start IS NOT NULL AND evidence_char_end IS NOT NULL AND evidence_char_start >= 0 AND evidence_char_start < evidence_char_end))",
            name=op.f("ck_stance_judgment_evidence_span"),
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name=op.f("ck_stance_judgment_confidence_ratio"),
        ),
        sa.ForeignKeyConstraint(
            ["passage_id"], ["passage.id"], name=op.f("fk_stance_judgment_passage_id_passage")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stance_judgment")),
        sa.UniqueConstraint(
            "passage_id",
            "hypothesis_hash",
            "engine",
            "engine_version",
            "prompt_version",
            name=op.f(
                "uq_stance_judgment_passage_id_hypothesis_hash_engine_engine_version_prompt_version"
            ),
        ),
    )
    op.create_table(
        "stance_feedback",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("stance_judgment_id", sa.Uuid(), nullable=False),
        sa.Column("suggested_label", sa.Text(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "suggested_label IN ('supports', 'contradicts', 'nuanced', 'off_topic')",
            name=op.f("ck_stance_feedback_suggested_label_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["stance_judgment_id"],
            ["stance_judgment.id"],
            name=op.f("fk_stance_feedback_stance_judgment_id_stance_judgment"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_stance_feedback_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stance_feedback")),
    )
    op.create_index(
        op.f("ix_stance_feedback_stance_judgment_id"),
        "stance_feedback",
        ["stance_judgment_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_stance_feedback_user_id"), "stance_feedback", ["user_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_stance_feedback_user_id"), table_name="stance_feedback")
    op.drop_index(op.f("ix_stance_feedback_stance_judgment_id"), table_name="stance_feedback")
    op.drop_table("stance_feedback")
    op.drop_table("stance_judgment")
    op.drop_index("ix_passage_topic_topic_id_passage_id", table_name="passage_topic")
    op.drop_table("passage_topic")
    op.drop_table("transcript_segment")
    op.drop_index(op.f("ix_speaker_attribution_validated_by"), table_name="speaker_attribution")
    op.drop_index(op.f("ix_speaker_attribution_transcript_id"), table_name="speaker_attribution")
    op.drop_index(op.f("ix_speaker_attribution_person_id"), table_name="speaker_attribution")
    op.drop_table("speaker_attribution")
    op.drop_index("ix_passage_tsv", table_name="passage", postgresql_using="gin")
    op.drop_index("ix_passage_person_id_spoken_at", table_name="passage")
    op.drop_table("passage")
    op.drop_index(op.f("ix_verification_check_contribution_id"), table_name="verification_check")
    op.drop_table("verification_check")
    op.drop_index(op.f("ix_transcript_source_id"), table_name="transcript")
    op.drop_table("transcript")
    op.drop_index(op.f("ix_statement_source_id"), table_name="statement")
    op.drop_index("ix_statement_person_id_spoken_at", table_name="statement")
    op.drop_index(op.f("ix_statement_contributor_id"), table_name="statement")
    op.drop_index(op.f("ix_statement_contribution_id"), table_name="statement")
    op.drop_table("statement")
    op.drop_index(op.f("ix_source_archive_source_id"), table_name="source_archive")
    op.drop_table("source_archive")
    op.drop_index(op.f("ix_right_of_reply_person_id"), table_name="right_of_reply")
    op.drop_table("right_of_reply")
    op.drop_index(op.f("ix_revision_contribution_id"), table_name="revision")
    op.drop_index(op.f("ix_revision_author_id"), table_name="revision")
    op.drop_table("revision")
    op.drop_index(op.f("ix_review_vote_voter_id"), table_name="review_vote")
    op.drop_table("review_vote")
    op.drop_index(op.f("ix_person_affiliation_person_id"), table_name="person_affiliation")
    op.drop_table("person_affiliation")
    op.drop_index(op.f("ix_contribution_score_scoring_run_id"), table_name="contribution_score")
    op.drop_table("contribution_score")
    op.drop_index(op.f("ix_context_turn_person_id"), table_name="context_turn")
    op.drop_table("context_turn")
    op.drop_index("ix_claim_query_person_id_hypothesis_hash", table_name="claim_query")
    op.drop_index("ix_claim_query_created_at", table_name="claim_query")
    op.drop_table("claim_query")
    op.drop_index(op.f("ix_source_publisher_id"), table_name="source")
    op.drop_index(op.f("ix_source_canonical_url"), table_name="source")
    op.drop_table("source")
    op.drop_table("reputation")
    op.drop_index(op.f("ix_raw_document_ingestion_run_id"), table_name="raw_document")
    op.drop_table("raw_document")
    op.drop_index(op.f("ix_rater_factor_scoring_run_id"), table_name="rater_factor")
    op.drop_table("rater_factor")
    op.drop_index(op.f("ix_person_created_by"), table_name="person")
    op.drop_table("person")
    op.drop_index("ix_moderation_action_target_type_target_id", table_name="moderation_action")
    op.drop_index(op.f("ix_moderation_action_report_id"), table_name="moderation_action")
    op.drop_index(op.f("ix_moderation_action_decided_by"), table_name="moderation_action")
    op.drop_table("moderation_action")
    op.drop_index(op.f("ix_contribution_status"), table_name="contribution")
    op.drop_index(op.f("ix_contribution_contributor_id"), table_name="contribution")
    op.drop_table("contribution")
    op.drop_index(op.f("ix_audit_event_actor_id"), table_name="audit_event")
    op.drop_table("audit_event")
    op.drop_index(op.f("ix_topic_parent_id"), table_name="topic")
    op.drop_table("topic")
    op.drop_table("scoring_run")
    op.drop_index("ix_report_target_type_target_id", table_name="report")
    op.drop_index(op.f("ix_report_status"), table_name="report")
    op.drop_table("report")
    op.drop_table("publisher")
    op.drop_table("pipeline_step")
    op.drop_table("ingestion_run")
    op.drop_index(
        "uq_app_user_email_hash",
        table_name="app_user",
        postgresql_where=sa.text("email_hash IS NOT NULL"),
    )
    op.drop_table("app_user")
    op.execute("DROP TEXT SEARCH CONFIGURATION paroles_fr")
    # Downgrading to base returns to an empty database, so the extensions go too. On a server
    # where they are shared with other schemas, drop these three lines.
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
    op.execute("DROP EXTENSION IF EXISTS unaccent")
    op.execute("DROP EXTENSION IF EXISTS vector")
