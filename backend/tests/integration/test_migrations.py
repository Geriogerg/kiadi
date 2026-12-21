# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
import re
from dataclasses import replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from paroles.adapters.db import mappers
from paroles.adapters.db.models import Base, PassageRow, enum_columns
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Passage,
    Person,
    Publisher,
    Source,
    Statement,
    VerificationCheck,
)
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PublisherKind,
    SourceKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import uuid7

from .conftest import alembic_config

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
EXPECTED_TABLES = len(Base.metadata.tables)


def _public_tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return {row[0] for row in rows} - {"alembic_version"}
    finally:
        engine.dispose()


def test_upgrade_downgrade_upgrade_on_a_fresh_database(database_url: str) -> None:
    config = alembic_config(database_url)

    command.upgrade(config, "head")
    assert _public_tables(database_url) == set(Base.metadata.tables)

    command.downgrade(config, "base")
    assert _public_tables(database_url) == set()

    command.upgrade(config, "head")
    assert len(_public_tables(database_url)) == EXPECTED_TABLES


def test_existing_affiliation_dates_get_the_coarsest_precision(database_url: str) -> None:
    """Migration 0005: a date imported without its precision is shown to the year, no finer."""
    config = alembic_config(database_url)
    command.upgrade(config, "0004")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            person_id = connection.execute(
                text(
                    "INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                    "VALUES ('Personne Exemple', 'other', 'curated', 'Q1234567') RETURNING id"
                )
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO person_affiliation (person_id, org_label, start_date, end_date) "
                    "VALUES (:person, 'Parti A', '2010-06-15', NULL), "
                    "(:person, 'Parti B', '2011-01-01', '2012-03-04'), "
                    "(:person, 'Parti C', NULL, NULL)"
                ),
                {"person": person_id},
            )

        command.upgrade(config, "0005")
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT org_label, start_date::text, start_precision, end_precision "
                    "FROM person_affiliation ORDER BY org_label"
                )
            ).all()
        # The stored day is kept (a downgrade loses nothing); the precision hides it.
        assert [tuple(row) for row in rows] == [
            ("Parti A", "2010-06-15", "year", None),
            ("Parti B", "2011-01-01", "year", "year"),
            ("Parti C", None, None, None),
        ]

        command.downgrade(config, "0004")
        with engine.connect() as connection:
            columns = connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'person_affiliation' AND column_name LIKE '%precision'"
                )
            ).all()
            kept = connection.execute(text("SELECT count(*) FROM person_affiliation")).scalar_one()
        assert columns == []
        assert kept == 3
    finally:
        engine.dispose()


def test_existing_aliases_become_search_aliases(database_url: str) -> None:
    """Migration 0006: what was imported from Wikidata is for search, never for attribution."""
    config = alembic_config(database_url)
    command.upgrade(config, "0005")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO person (display_name, kind, layer, wikidata_qid, aliases) "
                    "VALUES ('Personne Exemple', 'other', 'curated', 'Q1234567', "
                    "ARRAY['P. Exemple', 'Surnom'])"
                )
            )

        command.upgrade(config, "0006")
        with engine.begin() as connection:
            row = connection.execute(text("SELECT search_aliases, match_aliases FROM person")).one()
            connection.execute(text("UPDATE person SET match_aliases = ARRAY['Exemple (P.)']"))
        assert tuple(row) == (["P. Exemple", "Surnom"], [])

        command.downgrade(config, "0005")
        with engine.connect() as connection:
            merged = connection.execute(text("SELECT aliases FROM person")).scalar_one()
        # One column again: the curated name is kept rather than lost.
        assert merged == ["P. Exemple", "Surnom", "Exemple (P.)"]
    finally:
        engine.dispose()


def test_existing_statements_and_sources_get_their_precision_and_text_hash(
    database_url: str,
) -> None:
    """Migration 0008: an existing date is known to the day; the text hash is computed."""
    config = alembic_config(database_url)
    command.upgrade(config, "0007")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            ids = connection.execute(
                text(
                    "WITH u AS (INSERT INTO app_user (kind, handle) VALUES ('bot', 'bot:exemple') "
                    "RETURNING id), "
                    "p AS (INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                    "VALUES ('Personne Exemple', 'other', 'curated', 'Q1234567') RETURNING id), "
                    "s AS (INSERT INTO source (kind, canonical_url, origin, layer, published_at) "
                    "VALUES ('speech_text', 'https://exemple.example/a', 'bulk_import', 'curated', "
                    "'2026-11-28T00:00:00Z') RETURNING id), "
                    "c AS (INSERT INTO contribution (contributor_id, kind, payload, created_at, "
                    "status) SELECT id, 'add_statement', '{}', now(), 'published' FROM u "
                    "RETURNING id) "
                    "SELECT (SELECT id FROM p), (SELECT id FROM s), (SELECT id FROM c)"
                )
            ).one()
            connection.execute(
                text(
                    "INSERT INTO statement (source_id, person_id, text, language, "
                    "verification_level, visibility, layer, contribution_id, spoken_at) "
                    "VALUES (:source, :person, 'Texte d''exemple.', 'fr', 'official', 'public', "
                    "'curated', :contribution, '2026-11-26T09:00:00Z')"
                ),
                {"person": ids[0], "source": ids[1], "contribution": ids[2]},
            )

        command.upgrade(config, "0008")
        with engine.connect() as connection:
            statement = connection.execute(
                text("SELECT spoken_at_precision, text_sha256, source_record_id FROM statement")
            ).one()
            source = connection.execute(text("SELECT published_at_precision FROM source")).one()
        expected_hash = hashlib.sha256(b"Texte d'exemple.").hexdigest()
        assert tuple(statement) == ("day", expected_hash, None)
        assert tuple(source) == ("day",)

        command.downgrade(config, "0007")
        with engine.connect() as connection:
            kept = connection.execute(text("SELECT count(*) FROM statement")).scalar_one()
        assert kept == 1
    finally:
        engine.dispose()


def test_existing_passages_get_an_unknown_segmenter_version(database_url: str) -> None:
    """Migration 0010: a passage cut before versioned rules is version '0', cut again later."""
    config = alembic_config(database_url)
    command.upgrade(config, "0009")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "WITH u AS (INSERT INTO app_user (kind, handle) VALUES ('bot', 'bot:exemple') "
                    "RETURNING id), "
                    "p AS (INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                    "VALUES ('Personne Exemple', 'other', 'curated', 'Q1234567') RETURNING id), "
                    "s AS (INSERT INTO source (kind, canonical_url, origin, layer) "
                    "VALUES ('speech_text', 'https://exemple.example/a', 'bulk_import', 'curated') "
                    "RETURNING id), "
                    "c AS (INSERT INTO contribution (contributor_id, kind, payload, created_at, "
                    "status) SELECT id, 'add_statement', '{}', now(), 'published' FROM u "
                    "RETURNING id), "
                    "st AS (INSERT INTO statement (source_id, person_id, text, text_sha256, "
                    "language, verification_level, visibility, layer, contribution_id) "
                    "SELECT s.id, p.id, 'Texte d''exemple.', repeat('0', 64), 'fr', 'official', "
                    "'public', 'curated', c.id FROM s, p, c RETURNING id, person_id) "
                    "INSERT INTO passage (statement_id, person_id, ordinal, text, language, "
                    "layer, verification_level, visibility) "
                    "SELECT id, person_id, 0, 'Texte d''exemple.', 'fr', 'curated', 'official', "
                    "'public' FROM st"
                )
            )

        command.upgrade(config, "0010")
        with engine.connect() as connection:
            version = connection.execute(text("SELECT segmenter_version FROM passage")).one()
        assert tuple(version) == ("0",)

        command.downgrade(config, "0009")
        with engine.connect() as connection:
            kept = connection.execute(text("SELECT count(*) FROM passage")).scalar_one()
        assert kept == 1
    finally:
        engine.dispose()


def test_the_stored_text_hash_is_the_sha256_of_the_text(engine: Engine) -> None:
    _store(engine)

    with engine.connect() as connection:
        same = connection.execute(
            text(
                "SELECT text_sha256 = encode(sha256(convert_to(text, 'UTF8')), 'hex') "
                "FROM statement"
            )
        ).scalar_one()

    assert same is True


@pytest.mark.parametrize(
    ("first", "second", "allowed"),
    [
        ({"source_record_id": "p-1"}, {"source_record_id": "p-1", "text": "Autre."}, False),
        ({"source_record_id": None}, {"source_record_id": None}, False),
        ({"source_record_id": "p-1"}, {"source_record_id": "p-2"}, True),
        ({"source_record_id": None}, {"source_record_id": None, "text": "Autre."}, True),
    ],
)
def test_a_statement_is_identified_once_in_its_source(
    engine: Engine, first: dict[str, Any], second: dict[str, Any], *, allowed: bool
) -> None:
    """docs/11-format-entree.md §11.5: by its record ID, else by the hash of its text."""
    *_, statement, _passage, _check = _store(engine)
    with Session(engine) as session, session.begin():
        session.execute(
            text("UPDATE statement SET source_record_id = :rid"), {"rid": first["source_record_id"]}
        )

    another = replace(statement, id=uuid7(), **second)
    if allowed:
        with Session(engine) as session, session.begin():
            session.add(mappers.statement_to_row(another))
    else:
        with (
            pytest.raises(IntegrityError, match="uq_statement_source"),
            Session(engine) as session,
            session.begin(),
        ):
            session.add(mappers.statement_to_row(another))


def test_migrations_and_models_describe_the_same_schema(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": True}
        )
        differences = compare_metadata(context, Base.metadata)

    assert differences == []


# R16 (review m-03): Alembic compares neither the WHERE clause of a partial index nor the text of
# a CHECK constraint. PostgreSQL renders both, for the migrated schema and for a schema built from
# the models in the same database (so that the extensions and the text search configuration are
# the same).
_INDEXES = text(
    "SELECT t.relname, i.relname, pg_get_indexdef(i.oid) FROM pg_index x "
    "JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class t ON t.oid = x.indrelid "
    "JOIN pg_namespace n ON n.oid = t.relnamespace "
    "WHERE n.nspname = :schema AND t.relname <> 'alembic_version'"
)
_CONSTRAINTS = text(
    "SELECT t.relname, c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
    "JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace "
    "WHERE n.nspname = :schema AND t.relname <> 'alembic_version'"
    # NOT NULL (PostgreSQL 18 names it after the column it was created on, a rename keeps the old
    # name): Alembic already compares nullability.
    " AND c.contype <> 'n'"
)


def _definitions(owner_engine: Engine, query: Any) -> tuple[dict[Any, str], dict[Any, str]]:
    """The definitions ``query`` reads, in the migrated schema and in one built from the models."""

    def read(connection: Any, schema: str) -> dict[Any, str]:
        rows = connection.execute(query, {"schema": schema})
        unqualified = re.compile(r"\b(?:public|models)\.")
        return {(table, name): unqualified.sub("", sql) for table, name, sql in rows}

    with owner_engine.connect() as connection:
        connection.execute(text("CREATE SCHEMA models"))
        connection.execute(text("SET LOCAL search_path TO models, public"))  # ends at rollback
        Base.metadata.create_all(
            connection.execution_options(schema_translate_map={None: "models"}), checkfirst=False
        )
        migrated, modelled = read(connection, "public"), read(connection, "models")
        connection.rollback()
    return migrated, modelled


def test_partial_indexes_match_the_models(owner_engine: Engine) -> None:
    migrated, modelled = _definitions(owner_engine, _INDEXES)

    assert any(" WHERE " in sql for sql in modelled.values())  # partial indexes are compared
    assert migrated == modelled


def test_check_constraints_match_the_models(owner_engine: Engine) -> None:
    """Every constraint: checks, and also keys with their deletion rules."""
    migrated, modelled = _definitions(owner_engine, _CONSTRAINTS)

    assert any(sql.startswith("CHECK") for sql in modelled.values())
    assert migrated == modelled


GENERATED_COLUMNS = [
    (table.name, column.name, column)
    for table in Base.metadata.tables.values()
    for column in table.columns
    if column.computed is not None
]
_STORED_EXPRESSION = text(
    "SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d "
    "JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum "
    "WHERE d.adrelid = CAST(:table AS regclass) AND a.attname = :column"
)


@pytest.mark.parametrize(("table", "column_name", "column"), GENERATED_COLUMNS, ids=str)
def test_generated_columns_compute_what_the_models_say(
    engine: Engine, table: str, column_name: str, column: Any
) -> None:
    # Alembic does not compare generated expressions, so the drift test above cannot see a
    # migration and a model that disagree on one. PostgreSQL rewrites expressions (casts,
    # parentheses): it renders the model's expression too, on a temporary copy of the table.
    probe = f"probe_{table}"
    column_type = column.type.compile(dialect=engine.dialect)
    expression = str(column.computed.sqltext)
    with engine.connect() as connection:
        connection.execute(text(f"CREATE TEMP TABLE {probe} (LIKE {table})"))
        connection.execute(
            text(
                f"ALTER TABLE {probe} ADD COLUMN probe {column_type} "
                f"GENERATED ALWAYS AS ({expression}) STORED"
            )
        )
        expected = connection.execute(
            _STORED_EXPRESSION, {"table": probe, "column": "probe"}
        ).scalar_one()
        stored = connection.execute(
            _STORED_EXPRESSION, {"table": table, "column": column_name}
        ).scalar_one()
        connection.rollback()

    assert stored == expected


@pytest.mark.parametrize(
    ("table", "column", "enum_cls"),
    enum_columns(),
    ids=lambda value: getattr(value, "__name__", value),
)
def test_enum_check_constraint_lists_exactly_the_domain_values(
    engine: Engine, table: str, column: str, enum_cls: type[StrEnum]
) -> None:
    with engine.connect() as connection:
        definition = connection.execute(
            text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"),
            {"name": f"ck_{table}_{column}_enum"},
        ).scalar_one()

    assert set(re.findall(r"'([a-z_]+)'", definition)) == {member.value for member in enum_cls}


def test_enum_column_refuses_an_unknown_value(engine: Engine) -> None:
    insert = text("INSERT INTO app_user (kind, handle) VALUES (:kind, :handle)")
    with engine.begin() as connection:
        for kind in UserKind:
            prefix = "bot:" if kind is UserKind.BOT else ""
            connection.execute(insert, {"kind": kind.value, "handle": f"{prefix}h-{kind.value}"})

    with pytest.raises(IntegrityError, match="ck_app_user_kind_enum"), engine.begin() as connection:
        connection.execute(insert, {"kind": "superuser", "handle": "h-x"})


def _entities() -> tuple[
    AppUser, Person, Publisher, Source, Contribution, Statement, Passage, VerificationCheck
]:
    """A consistent set of synthetic entities (no real person, publisher or quote)."""
    user = AppUser(
        id=uuid7(), kind=UserKind.HUMAN, handle="exemple_42", created_at=NOW, roles=("reviewer",)
    )
    person = Person(
        id=uuid7(),
        display_name="Personne Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.COMMUNITY,
        wikidata_qid="Q1234567",
        search_aliases=("P. Exemple",),
        match_aliases=("Exemple (P.)",),
        country_codes=("FR",),
        languages=("fr", "en"),
        created_by=user.id,
        public_figure_basis="wikidata",
    )
    publisher = Publisher(
        id=uuid7(),
        name="Éditeur Exemple",
        domain="exemple.example",
        kind=PublisherKind.MEDIA,
        trust_tier=TrustTier.IDENTIFIED_MEDIA,
    )
    source = Source(
        id=uuid7(),
        kind=SourceKind.PRESS_ARTICLE,
        canonical_url="https://exemple.example/article/1",
        layer=DataLayer.COMMUNITY,
        origin=OriginKind.CONTRIBUTION,
        publisher_id=publisher.id,
        external_id="article-1",
        title="Titre d'exemple",
        published_at=NOW,
        published_at_precision=DatePrecision.DAY,
        license="all-rights-reserved",
        retrieved_at=NOW,
    )
    contribution = Contribution(
        id=uuid7(),
        contributor_id=user.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload={"source_url": source.canonical_url, "nested": {"n": 1}},
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
        decided_at=NOW,
        decision_reason="automatic checks passed",
    )
    statement = Statement(
        id=uuid7(),
        source_id=source.id,
        person_id=person.id,
        text="Le palais de l'Élysée est un exemple de texte synthétique.",
        language="fr",
        layer=DataLayer.COMMUNITY,
        verification_level=VerificationLevel.AUTO_VERIFIED,
        visibility=Visibility.PUBLIC,
        contribution_id=contribution.id,
        contributor_id=user.id,
        char_start=10,
        char_end=68,
        spoken_at=NOW,
        spoken_at_precision=DatePrecision.DAY,
        attribution_confidence=0.8,
        source_record_id="paragraphe-1",
    )
    passage = Passage(
        id=uuid7(),
        statement_id=statement.id,
        person_id=person.id,
        ordinal=0,
        text=statement.text,
        language="fr",
        layer=DataLayer.COMMUNITY,
        verification_level=VerificationLevel.AUTO_VERIFIED,
        visibility=Visibility.PUBLIC,
        char_start=0,
        char_end=58,
        spoken_at=NOW,
        segmenter_version="1",
    )
    check = VerificationCheck(
        id=uuid7(),
        contribution_id=contribution.id,
        kind=CheckKind.TEXT_MATCH,
        result=CheckResult.PASS,
        engine="fuzzy-match",
        engine_version="1",
        created_at=NOW,
        score=0.8,
        details={"matched_chars": 58},
    )
    return user, person, publisher, source, contribution, statement, passage, check


def _store(
    engine: Engine,
) -> tuple[AppUser, Person, Publisher, Source, Contribution, Statement, Passage, VerificationCheck]:
    entities = _entities()
    user, person, publisher, source, contribution, statement, passage, check = entities
    with Session(engine) as session, session.begin():
        for row in (
            mappers.app_user_to_row(user),
            mappers.person_to_row(person),
            mappers.publisher_to_row(publisher),
            mappers.source_to_row(source),
            mappers.contribution_to_row(contribution),
            mappers.statement_to_row(statement),
            mappers.passage_to_row(passage),
            mappers.verification_check_to_row(check),
        ):
            session.add(row)
            session.flush()
    return entities


def test_entities_round_trip_through_the_database(engine: Engine) -> None:
    user, person, publisher, source, contribution, statement, passage, check = _store(engine)

    with Session(engine) as session:
        loaded = (
            mappers.app_user_to_domain(session.get_one(mappers.AppUserRow, user.id)),
            mappers.person_to_domain(session.get_one(mappers.PersonRow, person.id)),
            mappers.publisher_to_domain(session.get_one(mappers.PublisherRow, publisher.id)),
            mappers.source_to_domain(session.get_one(mappers.SourceRow, source.id)),
            mappers.contribution_to_domain(
                session.get_one(mappers.ContributionRow, contribution.id)
            ),
            mappers.statement_to_domain(session.get_one(mappers.StatementRow, statement.id)),
            mappers.passage_to_domain(session.get_one(mappers.PassageRow, passage.id)),
            mappers.verification_check_to_domain(
                session.get_one(mappers.VerificationCheckRow, check.id)
            ),
        )

    assert loaded == (user, person, publisher, source, contribution, statement, passage, check)
    # Enum columns come back as domain enums, not bare strings.
    assert loaded[5].verification_level is VerificationLevel.AUTO_VERIFIED


def test_database_generates_uuid_v7_primary_keys(engine: Engine) -> None:
    with engine.begin() as connection:
        generated = connection.execute(
            text("INSERT INTO app_user (kind, handle) VALUES ('human', 'auto-id') RETURNING id")
        ).scalar_one()

    assert generated.version == 7


def test_paroles_fr_ignores_accents(engine: Engine) -> None:
    with engine.connect() as connection:
        matches = connection.execute(
            text("SELECT to_tsvector('paroles_fr', 'élysée') @@ to_tsquery('paroles_fr', 'elysee')")
        ).scalar_one()
        stems = connection.execute(
            text(
                "SELECT to_tsvector('paroles_fr', 'les réformes') "
                "@@ plainto_tsquery('paroles_fr', 'reforme')"
            )
        ).scalar_one()

    assert matches is True
    assert stems is True


def test_passage_search_vector_follows_the_passage_language(engine: Engine) -> None:
    *_, passage, _check = _store(engine)
    english_id = uuid7()
    with Session(engine) as session, session.begin():
        french = session.get_one(PassageRow, passage.id)
        session.add(
            PassageRow(
                id=english_id,
                statement_id=french.statement_id,
                person_id=french.person_id,
                ordinal=1,
                text="The reforms were announced.",
                language="en",
                layer=french.layer,
                verification_level=french.verification_level,
                visibility=Visibility.PUBLIC,
                segmenter_version="1",
            )
        )

    find = text(
        "SELECT id FROM passage WHERE tsv @@ plainto_tsquery(CAST(:config AS regconfig), :q)"
    )
    with engine.connect() as connection:
        french_hits = connection.execute(find, {"config": "paroles_fr", "q": "elysee"}).scalars()
        assert list(french_hits) == [passage.id]
        # No English configuration yet: exact words only ("simple"), no stemming.
        exact = connection.execute(find, {"config": "simple", "q": "reforms"}).scalars()
        assert list(exact) == [english_id]


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("is_direct_quote = false", "ck_statement_is_direct_quote"),
        ("spoken_at_precision = NULL", "ck_statement_spoken_at_precision_with_date"),
        ("spoken_at_precision = 'week'", "ck_statement_spoken_at_precision_enum"),
        ("text_sha256 = 'not-a-hash'", "ck_statement_text_sha256_hex"),
        ("source_record_id = '  '", "ck_statement_source_record_id_not_empty"),
        ("verification_level = 'pending'", "ck_statement_never_public_unverified"),
        ("contributor_id = NULL", "ck_statement_community_contributor"),
        ("start_ms = 2000, end_ms = 1000", "ck_statement_ms_span"),
        ("char_start = 5, char_end = NULL", "ck_statement_char_span"),
    ],
)
def test_statement_invariants_are_enforced_by_the_database(
    engine: Engine, change: str, constraint: str
) -> None:
    _store(engine)

    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(f"UPDATE statement SET {change}"))  # noqa: S608 (test constants)


def test_passage_copies_follow_the_statement(engine: Engine) -> None:
    *_, passage, _check = _store(engine)
    read = text("SELECT visibility, verification_level, is_searchable FROM passage WHERE id = :id")

    with engine.begin() as connection:
        assert connection.execute(read, {"id": passage.id}).one() == (
            "public",
            "auto_verified",
            True,
        )
        connection.execute(text("UPDATE statement SET visibility = 'hidden_moderated'"))

    with engine.connect() as connection:
        hidden = connection.execute(read, {"id": passage.id}).one()
    # Hiding the statement hides its passages in the same statement: nothing stays searchable.
    assert hidden == ("hidden_moderated", "auto_verified", False)


def test_unverifiable_passage_stays_public_but_leaves_the_default_search(engine: Engine) -> None:
    # ADR-0009: unverifiable content is out of the default search (`is_searchable`); the search
    # that opts in reads public passages (`visibility = 'public'`).
    *_, passage, _check = _store(engine)
    read = text("SELECT visibility, verification_level, is_searchable FROM passage WHERE id = :id")

    with engine.begin() as connection:
        connection.execute(text("UPDATE statement SET verification_level = 'unverifiable'"))

    with engine.connect() as connection:
        assert connection.execute(read, {"id": passage.id}).one() == (
            "public",
            "unverifiable",
            False,
        )


@pytest.mark.parametrize(
    "change",
    [
        "visibility = 'hidden_moderated'",
        "verification_level = 'official'",
        "layer = 'curated'",
        "person_id = uuidv7()",
    ],
)
def test_passage_copies_cannot_diverge_from_the_statement(
    engine: Engine, owner_engine: Engine, change: str
) -> None:
    _store(engine)

    # Even the owner: the application role may not update these columns at all (R15).
    with pytest.raises(IntegrityError, match="fk_passage_"), owner_engine.begin() as connection:
        connection.execute(text(f"UPDATE passage SET {change}"))  # noqa: S608 (test constants)


def test_passage_is_searchable_cannot_be_written(engine: Engine) -> None:
    _store(engine)

    with pytest.raises(DBAPIError, match="generated"), engine.begin() as connection:
        connection.execute(text("UPDATE passage SET is_searchable = true"))


def test_embedding_always_names_its_model(engine: Engine) -> None:
    _store(engine)

    with (
        pytest.raises(IntegrityError, match="ck_passage_embedding_names_its_model"),
        engine.begin() as connection,
    ):
        connection.execute(text("UPDATE passage SET embedding_model = 'some-model'"))


_SET_VECTOR = text(
    "UPDATE passage SET embedding = CAST(array_fill(0.5, ARRAY[1024]) AS halfvec(1024)), "
    "embedding_model = :model"
)


# T18
def test_a_vector_must_be_of_the_model_of_the_index(engine: Engine) -> None:
    _store(engine)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO embedding_index (model_id) VALUES ('model-a')"))

    with (
        pytest.raises(IntegrityError, match="fk_passage_embedding_model_embedding_index"),
        engine.begin() as connection,
    ):
        connection.execute(_SET_VECTOR, {"model": "model-b"})
    with engine.begin() as connection:
        connection.execute(_SET_VECTOR, {"model": "model-a"})


# T19
@pytest.mark.parametrize(
    ("insert", "constraint"),
    [
        ("INSERT INTO embedding_index (model_id) VALUES ('model-b')", "pk_embedding_index"),
        ("INSERT INTO embedding_index (id, model_id) VALUES (2, 'model-b')", "ck_embedding_index"),
    ],
)
def test_the_vector_index_has_at_most_one_model(
    engine: Engine, insert: str, constraint: str
) -> None:
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO embedding_index (model_id) VALUES ('model-a')"))

    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(insert))


# T20
@pytest.mark.parametrize(
    "change",
    ["UPDATE embedding_index SET model_id = 'model-b'", "DELETE FROM embedding_index"],
)
def test_the_model_of_the_index_cannot_change_while_vectors_use_it(
    engine: Engine, owner_engine: Engine, change: str
) -> None:
    _store(engine)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO embedding_index (model_id) VALUES ('model-a')"))
        connection.execute(_SET_VECTOR, {"model": "model-a"})

    # As the owner: the application role may not delete the row at all.
    with (
        pytest.raises(IntegrityError, match="fk_passage_embedding_model_embedding_index"),
        owner_engine.begin() as connection,
    ):
        connection.execute(text(change))


_EVIDENCE = (
    "INSERT INTO contribution_evidence (contribution_id, storage_key, sha256, final_url, "
    "captured_at) VALUES (uuidv7(), {key}, {sha}, {url}, now())"
)
_HEX = "'" + "0" * 64 + "'"


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        (
            "INSERT INTO app_user (kind, handle) VALUES ('human', 'bot:imposteur')",
            "ck_app_user_bot_prefix",
        ),
        (
            "INSERT INTO app_user (kind, handle) VALUES ('human', 'Avec Espace')",
            "ck_app_user_handle_format",
        ),
        (
            "INSERT INTO source (kind, canonical_url, origin, layer) "
            "VALUES ('audio', '', 'contribution', 'community')",
            "ck_source_canonical_url_http",
        ),
        (
            "INSERT INTO transcript_segment (transcript_id, ordinal, start_ms, end_ms, text) "
            "VALUES (uuidv7(), 0, 500, 500, 'x')",
            "ck_transcript_segment_ms_span",
        ),
        # S21 (migration 0035): a step counts its attempts from zero and keeps only a fixed code
        # of its last error, never the text of an exception.
        (
            "INSERT INTO pipeline_step (entity_type, entity_id, step, status, attempts) "
            "VALUES ('contribution', uuidv7(), 'verify', 'running', -1)",
            "ck_pipeline_step_attempts_not_negative",
        ),
        (
            "INSERT INTO pipeline_step (entity_type, entity_id, step, status, last_error) "
            "VALUES ('contribution', uuidv7(), 'verify', 'failed', 'ConnectError: http://x')",
            "ck_pipeline_step_last_error_code",
        ),
        (
            "INSERT INTO pipeline_step (entity_type, entity_id, step, status) "
            "VALUES ('contribution', uuidv7(), 'verify', 'pending')",
            "ck_pipeline_step_status_enum",
        ),
        (
            "INSERT INTO source_archive (source_id, provider, status) "
            "VALUES (uuidv7(), 'internal_snapshot', 'gone')",
            "ck_source_archive_status_enum",
        ),
        # The copy of a page a contribution is held on: named by its SHA-256, read at an http(s)
        # address (migration 0035).
        (
            _EVIDENCE.format(key="'kept/a.gz'", sha="'ABC'", url="'https://exemple.example/a'"),
            "ck_contribution_evidence_sha256_hex",
        ),
        (
            _EVIDENCE.format(key="'kept/a.gz'", sha=_HEX, url="'file:///etc/passwd'"),
            "ck_contribution_evidence_final_url_http",
        ),
        (
            _EVIDENCE.format(key="' '", sha=_HEX, url="'https://exemple.example/a'"),
            "ck_contribution_evidence_storage_key_not_empty",
        ),
        # Its content type as received, when it has one, is never empty (migration 0036).
        (
            "INSERT INTO contribution_evidence (contribution_id, storage_key, sha256, final_url, "
            "captured_at, content_type) VALUES (uuidv7(), 'kept/a.gz', repeat('0', 64), "
            "'https://exemple.example/a', now(), '')",
            "ck_contribution_evidence_content_type_length",
        ),
    ],
)
def test_other_domain_invariants_are_enforced_by_the_database(
    engine: Engine, statement: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(statement))


# S15-A6: a notice, a decision and a reply are legal records. The database refuses a notice
# without its explanation, its good-faith declaration or a known kind of target, a decision
# without its facts, its ground, or about anything but a statement, and a reply without its
# text, the name or the capacity of who asks, about anything but a statement, published without
# its time or refused without a reason, whatever wrote them. Synthetic text, fictional names.
_REPORT = (
    "INSERT INTO report (target_type, target_id, category, explanation, good_faith_declared,"
    " status) VALUES ('{target}', uuidv7(), 'not_a_quote', '{explanation}', {good_faith},"
    " 'received')"
)
_A_REPORT = {"target": "statement", "explanation": "Une explication.", "good_faith": "true"}
_ACTION = (
    "INSERT INTO moderation_action (target_type, target_id, action, facts_and_circumstances,"
    " legal_or_policy_ground) VALUES ('{target}', uuidv7(), 'hide', '{facts}', '{ground}')"
)
_AN_ACTION = {"target": "statement", "facts": "Des faits.", "ground": "Un fondement."}
# S25: what a moderator attests is one of fixed words.
_ACTION_ATTESTING_A_FEELING = (
    "INSERT INTO moderation_action (target_type, target_id, action, facts_and_circumstances,"
    " legal_or_policy_ground, attestations) VALUES ('contribution', uuidv7(), 'approve',"
    " 'Des faits.', 'Un fondement.', '{read_at_source,by_feeling}')"
)
_REPLY = (
    "INSERT INTO right_of_reply (person_id, target_type, target_id, requester_name,"
    " requester_capacity, text, status, published_at, refusal_reason, decided_at) VALUES ("
    "(SELECT id FROM person LIMIT 1), {target}, {target_id}, {name}, '{capacity}', '{text}',"
    " '{status}', {published_at}, {reason}, {decided_at})"
)
_A_REPLY = {
    "target": "'statement'",
    "target_id": "uuidv7()",
    "name": "'Camille Exemple'",
    "capacity": "person",
    "text": "Une réponse.",
    "status": "received",
    "published_at": "NULL",
    "reason": "NULL",
    "decided_at": "NULL",
}
_DECIDED = {"decided_at": "now()"}
_A_PUBLISHED_REPLY = _A_REPLY | _DECIDED | {"status": "published", "published_at": "now()"}
_A_REFUSED_REPLY = _A_REPLY | _DECIDED | {"status": "refused", "reason": "'Un motif.'"}
_REPLY_DECIDED = "ck_right_of_reply_decided_at_when_closed"
# Only the purge empties it, and only for a published reply (migration 0028).
_REPLY_NAMED = "ck_right_of_reply_requester_named_unless_published"
_REPLY_TARGET = "ck_right_of_reply_target_is_statement"
_REPLY_PUBLISHED = "ck_right_of_reply_published_at_when_published"


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        (_REPORT.format(**_A_REPORT | {"explanation": "   "}), "ck_report_explanation_not_empty"),
        (_REPORT.format(**_A_REPORT | {"target": "person"}), "ck_report_target_type_enum"),
        (_REPORT.format(**_A_REPORT | {"good_faith": "false"}), "ck_report_good_faith_declared"),
        (
            _ACTION.format(**_AN_ACTION | {"facts": " "}),
            "ck_moderation_action_facts_and_circumstances_not_empty",
        ),
        (
            _ACTION.format(**_AN_ACTION | {"ground": ""}),
            "ck_moderation_action_legal_or_policy_ground_not_empty",
        ),
        (
            _ACTION.format(**_AN_ACTION | {"target": "passage"}),
            "ck_moderation_action_target_type_enum",
        ),
        (_ACTION_ATTESTING_A_FEELING, "ck_moderation_action_attestations_enum"),
        (_REPLY.format(**_A_REPLY | {"text": "  "}), "ck_right_of_reply_text_not_empty"),
        (_REPLY.format(**_A_REPLY | {"name": "' '"}), "ck_right_of_reply_requester_name_not_empty"),
        (_REPLY.format(**_A_REPLY | {"name": "NULL"}), _REPLY_NAMED),
        (_REPLY.format(**_A_REFUSED_REPLY | {"name": "NULL"}), _REPLY_NAMED),
        (
            _REPLY.format(**_A_REPLY | {"capacity": "journalist"}),
            "ck_right_of_reply_requester_capacity_enum",
        ),
        (_REPLY.format(**_A_REPLY | {"target": "'passage'"}), _REPLY_TARGET),
        (_REPLY.format(**_A_REPLY | {"target": "NULL"}), _REPLY_TARGET),
        (_REPLY.format(**_A_REPLY | {"target_id": "NULL"}), _REPLY_TARGET),
        (_REPLY.format(**_A_REPLY | _DECIDED | {"status": "published"}), _REPLY_PUBLISHED),
        (_REPLY.format(**_A_REPLY | {"published_at": "now()"}), _REPLY_PUBLISHED),
        (
            _REPLY.format(**_A_REPLY | _DECIDED | {"status": "refused"}),
            "ck_right_of_reply_refusal_reason_when_refused",
        ),
        (_REPLY.format(**_A_PUBLISHED_REPLY | {"decided_at": "NULL"}), _REPLY_DECIDED),
        (_REPLY.format(**_A_REFUSED_REPLY | {"decided_at": "NULL"}), _REPLY_DECIDED),
        (_REPLY.format(**_A_REPLY | _DECIDED), _REPLY_DECIDED),
    ],
    ids=[
        "report-blank-explanation",
        "report-unknown-target-type",
        "report-without-good-faith",
        "action-blank-facts",
        "action-blank-ground",
        "action-on-a-passage",
        "action-with-an-unknown-attestation",
        "reply-blank-text",
        "reply-blank-name",
        "reply-open-without-a-name",
        "reply-refused-without-a-name",
        "reply-unknown-capacity",
        "reply-not-on-a-statement",
        "reply-without-a-kind-of-target",
        "reply-without-a-target",
        "reply-published-without-its-time",
        "reply-with-a-publication-time-but-not-published",
        "reply-refused-without-a-reason",
        "reply-published-without-the-time-of-its-decision",
        "reply-refused-without-the-time-of-its-decision",
        "reply-open-with-a-time-of-decision",
    ],
)
def test_a_report_or_an_action_without_its_required_text_is_refused_by_the_database(
    engine: Engine, statement: str, constraint: str
) -> None:
    with engine.begin() as connection:  # complete ones are taken
        connection.execute(text(_REPORT.format(**_A_REPORT)))
        connection.execute(text(_ACTION.format(**_AN_ACTION)))
        connection.execute(
            text(
                "INSERT INTO person (display_name, kind, layer, status)"
                " VALUES ('Personne Exemple', 'other', 'community', 'proposed')"
            )
        )
        # A published reply whose sender the purge erased is complete too.
        erased = _A_PUBLISHED_REPLY | {"name": "NULL"}
        for complete in (_A_REPLY, _A_PUBLISHED_REPLY, _A_REFUSED_REPLY, erased):
            connection.execute(text(_REPLY.format(**complete)))

    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(statement))


# S25: a decision names a statement, a contribution (approved or refused) or a report (refused).
@pytest.mark.parametrize(
    ("target", "action"),
    [
        ("statement", "hide"),
        ("contribution", "approve"),
        ("contribution", "reject"),
        ("report", "reject_report"),
        ("statement", "uphold"),
    ],
)
def test_a_decision_names_a_statement_a_contribution_or_a_report(
    engine: Engine, target: str, action: str
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO moderation_action (target_type, target_id, action,"
                " facts_and_circumstances, legal_or_policy_ground, sent_to_author, attestations)"
                " VALUES (:target, uuidv7(), :action, 'Des faits.', 'Un fondement.',"
                " true, '{read_at_source,persons_words}')"
            ),
            {"target": target, "action": action},
        )
        stored = connection.execute(
            text("SELECT sent_to_author, attestations FROM moderation_action")
        ).one()
    assert tuple(stored) == (True, ["read_at_source", "persons_words"])


def test_a_decision_of_s15_is_not_sent_to_its_author_and_attests_nothing(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text(_ACTION.format(**_AN_ACTION)))
        stored = connection.execute(
            text("SELECT sent_to_author, attestations FROM moderation_action")
        ).one()
    assert tuple(stored) == (False, [])


def test_going_back_before_0038_keeps_every_decision_or_refuses(database_url: str) -> None:
    """Migration 0038: a database holding only decisions about statements goes back; one that
    holds a decision about a contribution refuses to, since the older schema cannot hold it and
    a decision is never deleted."""
    config = alembic_config(database_url)
    command.upgrade(config, "0038")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(text(_ACTION.format(**_AN_ACTION)))
        command.downgrade(config, "0037")
        with engine.connect() as connection:
            kept = connection.execute(text("SELECT action FROM moderation_action")).scalars().all()
        assert kept == ["hide"]

        command.upgrade(config, "0038")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO moderation_action (target_type, target_id, action,"
                    " facts_and_circumstances, legal_or_policy_ground)"
                    " VALUES ('contribution', uuidv7(), 'approve', 'Des faits.', 'Un fondement.')"
                )
            )
        with pytest.raises(IntegrityError):
            command.downgrade(config, "0037")
    finally:
        engine.dispose()


# S25c: an appeal contests one decision a person took, once; it stays open until an answer (a
# later decision) closes it, or it is withdrawn. Synthetic text, a fictional account.
_APPEAL = (
    "INSERT INTO appeal (decision_id, contribution_id, appellant_id, explanation, status,"
    " decided_at, outcome_id) VALUES ({decision}, {contribution}, {appellant}, {explanation},"
    " '{status}', {decided_at}, {outcome})"
)
_AN_APPEAL = {
    "explanation": "'Les mots sont sur la page, au troisième paragraphe.'",
    "status": "open",
    "decided_at": "NULL",
    "outcome": "NULL",
}
_ANSWERED = {"decided_at": "now()", "outcome": "{answer}"}


def _a_refused_contribution(connection: Any) -> dict[str, str]:
    """A refused contribution, the refusal it may appeal, another refusal and an approval."""
    user = connection.execute(
        text("INSERT INTO app_user (kind, handle) VALUES ('human', 'exemple_42') RETURNING id")
    ).scalar_one()
    contribution = connection.execute(
        text(
            "INSERT INTO contribution (contributor_id, kind, payload, status, decided_at)"
            " VALUES (:user, 'add_statement', '{}', 'rejected', now()) RETURNING id"
        ),
        {"user": user},
    ).scalar_one()

    def decided(action: str) -> str:
        found = connection.execute(
            text(
                "INSERT INTO moderation_action (target_type, target_id, action,"
                " facts_and_circumstances, legal_or_policy_ground)"
                " VALUES ('contribution', :contribution, :action, 'Des faits.', 'Un fondement.')"
                " RETURNING id"
            ),
            {"contribution": contribution, "action": action},
        ).scalar_one()
        return f"'{found}'"

    return {
        "appellant": f"'{user}'",
        "contribution": f"'{contribution}'",
        "decision": decided("reject"),
        "other": decided("reject"),
        "answer": decided("approve"),
    }


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"explanation": "'  '"}, "ck_appeal_explanation_not_empty"),
        ({"explanation": "repeat('a', 2001)"}, "ck_appeal_explanation_length"),
        ({"status": "lost", "decided_at": "now()"}, "ck_appeal_status_enum"),
        ({"decided_at": "now()"}, "ck_appeal_decided_at_when_closed"),
        ({"status": "withdrawn"}, "ck_appeal_decided_at_when_closed"),
        ({"status": "upheld", "decided_at": "now()"}, "ck_appeal_outcome_when_answered"),
        ({"status": "withdrawn"} | _ANSWERED, "ck_appeal_outcome_when_answered"),
        (
            {"status": "reversed", "decided_at": "now()", "outcome": "{other}"},
            "ck_appeal_outcome_is_another_decision",
        ),
        ({"decision": "uuidv7()"}, "fk_appeal_decision_id_moderation_action"),
    ],
    ids=[
        "blank-explanation",
        "explanation-too-long",
        "unknown-status",
        "open-with-a-decision-time",
        "closed-without-its-time",
        "upheld-without-its-answer",
        "withdrawn-with-an-answer",
        "answered-by-the-decision-it-contests",
        "of-no-decision",
    ],
)
def test_an_appeal_names_one_decision_and_closes_with_its_answer(
    engine: Engine, changes: dict[str, str], constraint: str
) -> None:
    with engine.begin() as connection:
        rows = _a_refused_contribution(connection)
        answered = rows | _AN_APPEAL | _ANSWERED | {"status": "reversed"}
        connection.execute(  # a complete one is taken, and closed by its answer
            text(_APPEAL.format(**answered).format(**rows))
        )

    statement = _APPEAL.format(**rows | _AN_APPEAL | {"decision": rows["other"]} | changes)
    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(statement.format(**rows)))


def test_a_decision_is_appealed_once_and_a_contribution_has_one_open_appeal(
    engine: Engine,
) -> None:
    with engine.begin() as connection:
        rows = _a_refused_contribution(connection)
        connection.execute(text(_APPEAL.format(**rows | _AN_APPEAL)))

    for changes, constraint in (
        ({}, "uq_appeal_decision_id"),  # the same decision again
        ({"decision": rows["other"]}, "uq_appeal_contribution_id_open"),
    ):
        statement = _APPEAL.format(**rows | _AN_APPEAL | changes)
        with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
            connection.execute(text(statement))

    # Once the first is answered, another decision on the same contribution may be appealed;
    # one answer closes one appeal only.
    answer, other = (rows[name].strip("'") for name in ("answer", "other"))
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE appeal SET status = 'upheld', decided_at = now(), outcome_id = :answer"),
            {"answer": answer},
        )
        connection.execute(text(_APPEAL.format(**rows | _AN_APPEAL | {"decision": rows["other"]})))
    with pytest.raises(IntegrityError, match="uq_appeal_outcome_id"), engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE appeal SET status = 'reversed', decided_at = now(), outcome_id = :answer"
                " WHERE decision_id = :other"
            ),
            {"answer": answer, "other": other},
        )


# S25c: a closed notice names the decision that answered it last, and when its sender was told.
@pytest.mark.parametrize(
    ("status", "decision", "sent", "constraint"),
    [
        ("in_review", "{decision}", "NULL", "ck_report_decision_when_closed"),
        ("actioned", "NULL", "now()", "ck_report_decision_sent_with_its_decision"),
        ("rejected", "uuidv7()", "NULL", "fk_report_decision_id_moderation_action"),
    ],
    ids=["open-with-a-decision", "told-of-no-decision", "of-no-decision"],
)
def test_a_report_names_its_latest_decision_and_when_its_sender_was_told(
    engine: Engine, status: str, decision: str, sent: str, constraint: str
) -> None:
    insert = _REPORT.replace("'received')", "'{status}', {decision_id}, {sent})").replace(
        "status)", "status, decision_id, decision_sent_at)"
    )
    with engine.begin() as connection:
        answer = connection.execute(text(_ACTION.format(**_AN_ACTION) + " RETURNING id")).scalar()
        closed = _A_REPORT | {"status": "actioned", "decision_id": f"'{answer}'", "sent": "now()"}
        connection.execute(text(insert.format(**closed)))  # a closed, told one is taken

    wrong = _A_REPORT | {"status": status, "decision_id": decision, "sent": sent}
    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(insert.format(**wrong).format(decision=f"'{answer}'")))


def test_going_back_before_0039_refuses_while_any_of_its_rows_exist(database_url: str) -> None:
    """Migration 0039: an empty appeal table goes back; one appeal, or a notice that names its
    decision, makes the downgrade refuse: an appeal or a decision is never deleted."""
    config = alembic_config(database_url)
    command.upgrade(config, "0039")
    engine = create_engine(database_url)
    try:
        command.downgrade(config, "0038")
        command.upgrade(config, "0039")
        with engine.begin() as connection:
            rows = _a_refused_contribution(connection)
            connection.execute(text(_APPEAL.format(**rows | _AN_APPEAL)))
        with pytest.raises(DBAPIError, match="0039"):
            command.downgrade(config, "0038")

        with engine.begin() as connection:
            connection.execute(text("DELETE FROM appeal"))
            answer = connection.execute(text("SELECT id FROM moderation_action LIMIT 1")).scalar()
            connection.execute(
                text(
                    _REPORT.format(**_A_REPORT)
                    .replace("status)", "status, decision_id)")
                    .replace("'received')", f"'actioned', '{answer}')")
                )
            )
        with pytest.raises(DBAPIError, match="0039"):
            command.downgrade(config, "0038")
    finally:
        engine.dispose()


def test_database_and_models_have_the_same_check_constraints(engine: Engine) -> None:
    """Alembic's comparison ignores CHECK constraints, so compare their names here."""
    expected = set()
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            if isinstance(constraint, CheckConstraint):
                prefix = f"ck_{table.name}_"
                expected.add(prefix + str(constraint.name).removeprefix(prefix))

    with engine.connect() as connection:
        actual = set(
            connection.execute(
                text(
                    "SELECT conname FROM pg_constraint "
                    "WHERE contype = 'c' AND connamespace = 'public'::regnamespace"
                )
            ).scalars()
        )

    assert actual == expected


def test_person_without_qid_must_be_proposed(engine: Engine) -> None:
    insert = text(
        "INSERT INTO person (display_name, kind, layer, status) "
        "VALUES ('Personne Exemple', 'other', 'community', :status)"
    )
    with engine.begin() as connection:
        connection.execute(insert, {"status": "proposed"})

    with (
        pytest.raises(IntegrityError, match="ck_person_qid_unless_proposed"),
        engine.begin() as connection,
    ):
        connection.execute(insert, {"status": "active"})


def test_expected_indexes_exist(engine: Engine) -> None:
    with engine.connect() as connection:
        indexes = dict(
            connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE tablename IN ('passage', 'contribution')"
                )
            ).all()
        )
        unindexed_foreign_keys = connection.execute(
            text(
                """
                SELECT c.conrelid::regclass::text || '.' || a.attname
                FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                WHERE c.contype = 'f'
                  AND c.connamespace = 'public'::regnamespace
                  AND NOT EXISTS (
                      SELECT 1 FROM pg_index i
                      WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1]
                  )
                """
            )
        ).scalars()

        assert "USING gin (tsv)" in indexes["ix_passage_tsv"]
        # T21: one vector index, cosine distance on half-precision vectors.
        assert (
            "USING hnsw (embedding halfvec_cosine_ops) WITH (m='16', ef_construction='64')"
            in indexes["ix_passage_embedding"]
        )
        assert "(person_id, spoken_at)" in indexes["ix_passage_person_id_spoken_at"]
        # Corrections of an entity are looked up by their target (import, export).
        target = indexes["ix_contribution_target_type_target_id"]
        assert "(target_type, target_id) WHERE (target_id IS NOT NULL)" in target
        # S21: the worker finds the contributions that wait for their checks by their status
        # (0001); its order is computed from their steps, which no index of contribution serves,
        # so no other index of contribution costs every change of status (0035 adds none).
        assert "(status)" in indexes["ix_contribution_status"]
        assert "ix_contribution_submitted_created_at_id" not in indexes
        assert list(unindexed_foreign_keys) == []


def test_a_published_reply_whose_sender_was_erased_survives_a_downgrade(database_url: str) -> None:
    """Migration 0028: only the purge empties the name, of a published reply; going back to a
    name that may not be empty gives it a fixed one, and the reply is kept."""
    config = alembic_config(database_url)
    command.upgrade(config, "0028")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO person (display_name, kind, layer, status)"
                    " VALUES ('Personne Exemple', 'other', 'community', 'proposed')"
                )
            )
            connection.execute(text(_REPLY.format(**_A_PUBLISHED_REPLY | {"name": "NULL"})))

        command.downgrade(config, "0027")
        with engine.begin() as connection:
            kept = connection.execute(
                text("SELECT requester_name, text, status FROM right_of_reply")
            ).one()
            nullable = connection.execute(
                text(
                    "SELECT is_nullable FROM information_schema.columns"
                    " WHERE table_name = 'right_of_reply' AND column_name = 'requester_name'"
                )
            ).scalar_one()
        assert tuple(kept) == ("[effacé]", "Une réponse.", "published")
        assert nullable == "NO"

        command.downgrade(config, "0026")
        with engine.connect() as connection:
            columns = connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_name = 'right_of_reply' AND column_name = 'decided_at'"
                )
            ).all()
        assert columns == []
    finally:
        engine.dispose()
