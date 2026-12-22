# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.models import AuditEventRow, PassageRow, RevisionRow, TranscriptRow
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.seed import BOT_HANDLES, seed_bot_users
from paroles.domain.contributor_tier import ContributorRecord
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Person,
    Publisher,
    Source,
    SpeakerAttribution,
    Statement,
    VerificationCheck,
)
from paroles.domain.enums import (
    AttributionMethod,
    AttributionStatus,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PersonStatus,
    PublisherKind,
    SourceKind,
    SpeakerRole,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import ChangeContextError, ConflictError, NotFoundError
from paroles.domain.ids import TranscriptId, uuid7
from paroles.domain.import_batch import BatchSample
from paroles.domain.verification_queue import DECISIONS_GATE
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def uow(session_factory: async_sessionmaker[AsyncSession]) -> SqlUnitOfWork:
    return SqlUnitOfWork(session_factory)


@pytest.fixture
async def author(uow: SqlUnitOfWork) -> AppUser:
    user = AppUser(id=uuid7(), kind=UserKind.HUMAN, handle="exemple_42", created_at=NOW)
    async with uow:
        await uow.users.add(user)
        await uow.commit()
    return user


# Synthetic data only: no real person, publisher or quote.
def a_person(**overrides: Any) -> Person:
    values: dict[str, Any] = {
        "id": uuid7(),
        "display_name": "Personne Exemple",
        "kind": PersonKind.POLITICIAN,
        "layer": DataLayer.CURATED,
        "wikidata_qid": "Q1234567",
    }
    return Person(**(values | overrides))


def a_source(**overrides: Any) -> Source:
    values: dict[str, Any] = {
        "id": uuid7(),
        "kind": SourceKind.SPEECH_TEXT,
        "canonical_url": "https://exemple.example/discours/1",
        "layer": DataLayer.CURATED,
        "origin": OriginKind.BULK_IMPORT,
        "external_id": "discours-1",
    }
    return Source(**(values | overrides))


async def _revisions(
    session_factory: async_sessionmaker[AsyncSession], entity_id: Any
) -> list[RevisionRow]:
    async with session_factory() as session:
        rows = await session.scalars(
            select(RevisionRow)
            .where(RevisionRow.entity_id == entity_id)
            .order_by(RevisionRow.revision)
        )
        return list(rows)


async def _count(session_factory: async_sessionmaker[AsyncSession], table: str) -> int:
    async with session_factory() as session:
        return int(await session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608


async def _stored_statement(
    uow: SqlUnitOfWork, author: AppUser, **overrides: Any
) -> tuple[Statement, ChangeContext]:
    """Store a person, a source, a contribution and one statement; return the statement."""
    person, source = (
        a_person(wikidata_qid=f"Q{uuid7().int % 10**9 + 1}"),
        a_source(external_id=str(uuid7())),
    )
    contribution = Contribution(
        id=uuid7(),
        contributor_id=author.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload={"source_url": source.canonical_url},
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
    )
    context = ChangeContext(
        author_id=author.id, reason="initial import", contribution_id=contribution.id
    )
    values: dict[str, Any] = {
        "id": uuid7(),
        "source_id": source.id,
        "person_id": person.id,
        "text": "Texte d'exemple, entièrement synthétique.",
        "language": "fr",
        "layer": DataLayer.CURATED,
        "verification_level": VerificationLevel.OFFICIAL,
        "visibility": Visibility.PUBLIC,
        "contribution_id": contribution.id,
        "spoken_at": NOW,
        "spoken_at_precision": DatePrecision.DAY,
    }
    if overrides.get("spoken_at", NOW) is None:
        values["spoken_at_precision"] = None
    statement = Statement(**(values | {"person_id": person.id} | overrides))
    async with uow:
        if await uow.persons.get(statement.person_id) is None:
            await uow.persons.add(replace(person, id=statement.person_id), context_without(context))
        await uow.sources.add(source, context_without(context))
        await uow.contributions.add(contribution)
        stored = await uow.statements.add(statement, context)
        await uow.commit()
    return stored, context


def context_without(context: ChangeContext) -> ChangeContext:
    """Same author and reason, not tied to a contribution (not stored yet at that point)."""
    return ChangeContext(author_id=context.author_id, reason=context.reason)


# --- Revisions -------------------------------------------------------------------------------


async def test_create_writes_revision_1_with_author_reason_and_snapshot(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    person = a_person(
        search_aliases=("P. Exemple",), match_aliases=("Exemple (P.)",), country_codes=("FR",)
    )
    async with uow:
        await uow.persons.add(person, ChangeContext(author_id=author.id, reason="registry sync"))
        await uow.commit()

    (revision,) = await _revisions(session_factory, person.id)
    assert (revision.entity_type, revision.revision) == ("person", 1)
    assert (revision.author_id, revision.reason) == (author.id, "registry sync")
    assert revision.data["display_name"] == "Personne Exemple"
    assert revision.data["search_aliases"] == ["P. Exemple"]
    assert revision.data["match_aliases"] == ["Exemple (P.)"]
    assert revision.data["kind"] == "politician"
    assert revision.data["id"] == str(person.id)


async def test_update_writes_revision_2_with_author_and_reason(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    statement, _ = await _stored_statement(uow, author)
    corrected = replace(statement, text="Texte d'exemple corrigé, toujours synthétique.")

    async with uow:
        updated = await uow.statements.update(
            corrected,
            ChangeContext(author_id=author.id, reason="typo fixed against the source"),
        )
        await uow.commit()

    first, second = await _revisions(session_factory, statement.id)
    assert (first.revision, second.revision) == (1, 2)
    assert (second.author_id, second.reason) == (author.id, "typo fixed against the source")
    assert first.data["text"] == statement.text
    assert second.data["text"] == corrected.text
    assert first.contribution_id == statement.contribution_id
    assert updated.current_revision == 2
    async with uow:
        assert await uow.statements.get(statement.id) == updated


async def test_update_without_change_writes_no_revision(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    person = a_person()
    context = ChangeContext(author_id=author.id, reason="registry sync")
    async with uow:
        await uow.persons.add(person, context)
        await uow.commit()

    async with uow:
        unchanged = await uow.persons.update(person, context)
        await uow.commit()

    assert unchanged == person
    assert len(await _revisions(session_factory, person.id)) == 1


@pytest.mark.parametrize("reason", ["", "   "])
def test_change_without_reason_is_refused(reason: str) -> None:
    with pytest.raises(ChangeContextError, match="reason"):
        ChangeContext(author_id=uuid7(), reason=reason)


def test_change_without_author_is_refused() -> None:
    with pytest.raises(ChangeContextError, match="author"):
        ChangeContext(author_id=None, reason="because")  # type: ignore[arg-type]


async def test_write_without_change_context_is_refused_and_stores_nothing(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with uow:
        with pytest.raises(ChangeContextError):
            await uow.persons.add(a_person(), None)  # type: ignore[arg-type]
        await uow.commit()

    assert await _count(session_factory, "person") == 0
    assert await _count(session_factory, "revision") == 0


async def test_entity_and_revision_are_lost_together_without_commit(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    async with uow:
        await uow.persons.add(a_person(), ChangeContext(author_id=author.id, reason="sync"))
        # no commit

    assert await _count(session_factory, "person") == 0
    assert await _count(session_factory, "revision") == 0


async def test_failed_revision_also_cancels_the_entity_write(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    unknown_author = ChangeContext(author_id=uuid7(), reason="sync")

    async with uow:
        with pytest.raises(ConflictError):
            await uow.persons.add(a_person(), unknown_author)

    assert await _count(session_factory, "person") == 0
    assert await _count(session_factory, "revision") == 0


async def test_updating_a_missing_entity_raises(uow: SqlUnitOfWork, author: AppUser) -> None:
    async with uow:
        with pytest.raises(NotFoundError):
            await uow.persons.update(a_person(), ChangeContext(author_id=author.id, reason="x"))


async def test_other_versioned_entities_are_versioned_too(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    context = ChangeContext(author_id=author.id, reason="registry sync")
    publisher = Publisher(
        id=uuid7(),
        name="Éditeur Exemple",
        domain="exemple.example",
        kind=PublisherKind.MEDIA,
        trust_tier=TrustTier.UNVERIFIED,
    )
    source = a_source()
    async with uow:
        await uow.publishers.add(publisher, context)
        await uow.sources.add(source, context)
        await uow.publishers.update(
            replace(publisher, trust_tier=TrustTier.IDENTIFIED_MEDIA), context
        )
        await uow.sources.update(replace(source, title="Titre d'exemple"), context)
        await uow.commit()

    async with uow:
        assert (await uow.publishers.get_by_domain("exemple.example")) is not None
        assert (await uow.sources.get_by_external_id(source.kind, "discours-1")) is not None
    publisher_revisions = await _revisions(session_factory, publisher.id)
    source_revisions = await _revisions(session_factory, source.id)
    assert [r.data["trust_tier"] for r in publisher_revisions] == ["unverified", "identified_media"]
    assert [r.data["title"] for r in source_revisions] == [None, "Titre d'exemple"]


async def test_statement_date_change_reaches_its_passages(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    statement, _ = await _stored_statement(uow, author)
    passage_id = uuid7()
    async with session_factory() as session, session.begin():
        session.add(
            PassageRow(
                id=passage_id,
                statement_id=statement.id,
                person_id=statement.person_id,
                ordinal=0,
                text=statement.text,
                language="fr",
                layer=statement.layer,
                verification_level=statement.verification_level,
                visibility=statement.visibility,
                spoken_at=statement.spoken_at,
                segmenter_version="1",
            )
        )
    later = NOW + timedelta(days=1)

    async with uow:
        await uow.statements.update(
            replace(statement, spoken_at=later, visibility=Visibility.HIDDEN_MODERATED),
            ChangeContext(author_id=author.id, reason="date corrected; hidden after a report"),
        )
        await uow.commit()

    async with session_factory() as session:
        passage = await session.get_one(PassageRow, passage_id)
    assert passage.spoken_at == later
    assert passage.visibility is Visibility.HIDDEN_MODERATED
    assert passage.is_searchable is False


async def _stored_transcript(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> TranscriptId:
    source = a_source(kind=SourceKind.AUDIO, external_id=str(uuid7()))
    async with uow:
        await uow.sources.add(source, ChangeContext(author_id=author.id, reason="podcast feed"))
        await uow.commit()
    transcript_id = TranscriptId(uuid7())
    async with session_factory() as session, session.begin():
        session.add(
            TranscriptRow(
                id=transcript_id,
                source_id=source.id,
                engine="asr-exemple",
                engine_version="1",
                raw={},
            )
        )
    return transcript_id


def a_proposal(transcript_id: TranscriptId, **overrides: Any) -> SpeakerAttribution:
    values: dict[str, Any] = {
        "id": uuid7(),
        "transcript_id": transcript_id,
        "speaker_label": "SPEAKER_01",
        "role": SpeakerRole.SUBJECT,
        "method": AttributionMethod.TEXT_CUES,
        "engine": "llm-exemple",
        "engine_version": "2026-11",
        "prompt_version": "attribution_v1",
        "confidence": 0.7,
        "evidence": {"cue": "présentation par l'animateur"},
    }
    return SpeakerAttribution(**(values | overrides))


async def test_speaker_attribution_is_versioned(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    transcript_id = await _stored_transcript(uow, session_factory, author)
    person = a_person()
    async with uow:
        await uow.persons.add(person, ChangeContext(author_id=author.id, reason="registry sync"))
        proposal = await uow.speaker_attributions.add(
            a_proposal(transcript_id, person_id=person.id),
            ChangeContext(author_id=author.id, reason="proposed from text cues"),
        )
        await uow.commit()
    validated = replace(
        proposal, status=AttributionStatus.VALIDATED, validated_by=author.id, validated_at=NOW
    )
    validation = ChangeContext(author_id=author.id, reason="checked by listening at 12:30")

    async with uow:
        await uow.speaker_attributions.update(validated, validation)
        await uow.speaker_attributions.update(validated, validation)  # unchanged: no revision
        await uow.commit()

    async with uow:
        assert await uow.speaker_attributions.get(proposal.id) == validated
    revisions = await _revisions(session_factory, proposal.id)
    assert [r.entity_type for r in revisions] == ["speaker_attribution"] * 2
    assert [r.data["status"] for r in revisions] == ["proposed", "validated"]
    assert revisions[1].author_id == author.id
    assert revisions[1].reason == "checked by listening at 12:30"


async def test_speaker_attribution_write_without_change_context_is_refused(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    transcript_id = await _stored_transcript(uow, session_factory, author)

    async with uow:
        with pytest.raises(ChangeContextError):
            await uow.speaker_attributions.add(a_proposal(transcript_id), None)  # type: ignore[arg-type]
        await uow.commit()

    assert await _count(session_factory, "speaker_attribution") == 0


# --- Public reads ----------------------------------------------------------------------------


async def test_public_reads_never_return_hidden_statements(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    person_id = uuid7()
    public, _ = await _stored_statement(uow, author, person_id=person_id)
    stored = {Visibility.PUBLIC: public}
    for visibility in (
        Visibility.HIDDEN_PENDING,
        Visibility.HIDDEN_MODERATED,
        Visibility.REMOVED_LEGAL,
    ):
        stored[visibility], _ = await _stored_statement(
            uow, author, person_id=person_id, visibility=visibility
        )
    pending, _ = await _stored_statement(
        uow,
        author,
        person_id=person_id,
        visibility=Visibility.HIDDEN_PENDING,
        verification_level=VerificationLevel.PENDING,
    )

    async with uow:
        listed = await uow.statements.list_public_for_person(person_id, include_unverifiable=True)
        assert [statement.id for statement in listed] == [public.id]
        for visibility, statement in stored.items():
            found = await uow.statements.get_public(statement.id)
            assert (found is not None) == (visibility is Visibility.PUBLIC)
            # The internal read still sees everything (moderation, history).
            assert await uow.statements.get(statement.id) is not None
        assert await uow.statements.get_public(pending.id) is None


@pytest.mark.parametrize("status", [PersonStatus.PROPOSED, PersonStatus.REJECTED])
async def test_public_reads_leave_out_persons_who_are_not_active(
    uow: SqlUnitOfWork, author: AppUser, status: PersonStatus
) -> None:
    # A person proposed by a user and not yet accepted, or rejected, has no public statement.
    person = a_person(wikidata_qid=f"Q{uuid7().int % 10**9 + 1}", status=status)
    async with uow:
        await uow.persons.add(person, ChangeContext(author_id=author.id, reason="proposed"))
        await uow.commit()
    statement, _ = await _stored_statement(uow, author, person_id=person.id)

    async with uow:
        assert await uow.statements.get_public(statement.id) is None
        listed = await uow.statements.list_public_for_person(person.id, include_unverifiable=True)
        assert list(listed) == []
        # The internal read still sees it (moderation, history).
        assert await uow.statements.get(statement.id) is not None


async def test_unverifiable_statements_are_listed_only_on_request(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    person_id = uuid7()
    verified, _ = await _stored_statement(uow, author, person_id=person_id, spoken_at=NOW)
    unverifiable, _ = await _stored_statement(
        uow,
        author,
        person_id=person_id,
        layer=DataLayer.COMMUNITY,
        contributor_id=author.id,
        verification_level=VerificationLevel.UNVERIFIABLE,
        spoken_at=NOW + timedelta(days=1),
    )

    async with uow:
        default = await uow.statements.list_public_for_person(person_id)
        opted_in = await uow.statements.list_public_for_person(person_id, include_unverifiable=True)

    assert [statement.id for statement in default] == [verified.id]
    assert [statement.id for statement in opted_in] == [unverifiable.id, verified.id]


# --- Contributions, audit, seed --------------------------------------------------------------


# S20: what a contributor sent stays as it was sent; only the status and the decision change.
async def test_only_the_status_and_the_decision_of_a_contribution_change(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    contribution = Contribution(
        id=uuid7(),
        contributor_id=author.id,
        kind=ContributionKind.ADD_SOURCE,
        payload={"url": "https://exemple.example/a"},
        created_at=NOW,
    )
    async with uow:
        await uow.contributions.add(contribution)
        await uow.commit()

    async with uow:
        await uow.contributions.set_status(
            replace(
                contribution,
                status=ContributionStatus.WITHDRAWN,
                decided_at=NOW,
                decision_reason="withdrawn by its contributor",
                payload={"url": "https://exemple.example/changed"},
            )
        )
        await uow.commit()

    async with uow:
        stored = await uow.contributions.get(contribution.id)
        assert stored == replace(
            contribution,
            status=ContributionStatus.WITHDRAWN,
            decided_at=NOW,
            decision_reason="withdrawn by its contributor",
        )
        with pytest.raises(NotFoundError):
            await uow.contributions.set_status(replace(contribution, id=uuid7()))


# S21 (ADR-0034 point 5): what the tier of an account is decided on, as the database holds it:
# its contributions that published a statement (each once), its statements moderation took
# down, its last contradicted contribution and its last refused one; nobody else's.
async def test_the_record_of_an_account_counts_what_its_tier_is_decided_on(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    other = AppUser(id=uuid7(), kind=UserKind.HUMAN, handle="autre_compte", created_at=NOW)
    person, source = a_person(), a_source()
    context = ChangeContext(author_id=author.id, reason="test")

    def contribution(by: AppUser, status: ContributionStatus, **more: Any) -> Contribution:
        return Contribution(
            id=uuid7(),
            contributor_id=by.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={},
            created_at=NOW,
            status=status,
            **more,
        )

    def statement(made_by: Contribution, words: str, visibility: Visibility) -> Statement:
        return Statement(
            id=uuid7(),
            source_id=source.id,
            person_id=person.id,
            text=words,
            language="fr",
            layer=DataLayer.COMMUNITY,
            verification_level=VerificationLevel.AUTO_VERIFIED,
            visibility=visibility,
            contribution_id=made_by.id,
            contributor_id=made_by.contributor_id,
        )

    def failed(on: Contribution, kind: CheckKind, at: datetime) -> VerificationCheck:
        return VerificationCheck(
            id=uuid7(),
            contribution_id=on.id,
            kind=kind,
            result=CheckResult.FAIL,
            engine="paroles-verifier",
            engine_version="test",
            created_at=at,
        )

    published = contribution(author, ContributionStatus.PUBLISHED)
    taken_down = contribution(author, ContributionStatus.PUBLISHED)
    contradicted = contribution(author, ContributionStatus.AWAITING_REVIEW)
    refused = contribution(
        author, ContributionStatus.AUTO_REJECTED, decided_at=NOW + timedelta(days=4)
    )
    theirs = contribution(other, ContributionStatus.AUTO_REJECTED, decided_at=NOW + timedelta(9))
    async with uow:
        before = await uow.contributions.record_of(author)
        await uow.users.add(other)
        await uow.persons.add(person, context)
        await uow.sources.add(source, context)
        for each in (published, taken_down, contradicted, refused, theirs):
            await uow.contributions.add(each)
        for made_by, words, visibility in (
            (published, "Premiers mots inventés.", Visibility.PUBLIC),
            (published, "Deuxièmes mots inventés.", Visibility.PUBLIC),
            (taken_down, "Mots retirés par la modération.", Visibility.HIDDEN_MODERATED),
            (theirs, "Mots d'un autre compte.", Visibility.REMOVED_LEGAL),
        ):
            await uow.statements.add(statement(made_by, words, visibility), context)
        for check in (
            failed(contradicted, CheckKind.TEXT_MATCH, NOW + timedelta(days=1)),
            failed(contradicted, CheckKind.SPEAKER_IDENTITY, NOW + timedelta(days=2)),
            failed(contradicted, CheckKind.URL_REACHABLE, NOW + timedelta(days=3)),
            failed(theirs, CheckKind.TEXT_MATCH, NOW + timedelta(days=8)),
        ):
            await uow.checks.add(check)
        record = await uow.contributions.record_of(author)
        await uow.commit()

    assert before == ContributorRecord(
        kind=UserKind.HUMAN,
        created_at=NOW,
        published_new=0,
        moderated_statements=0,
        last_contradiction_at=None,
        last_refusal_at=None,
    )
    assert record == ContributorRecord(
        kind=UserKind.HUMAN,
        created_at=NOW,
        published_new=2,
        moderated_statements=1,
        last_contradiction_at=NOW + timedelta(days=2),
        last_refusal_at=NOW + timedelta(days=4),
    )


async def test_audit_log_records_an_event(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    target_id = uuid7()
    async with uow:
        await uow.audit.record(
            "statement.hidden",
            actor_id=author.id,
            target_type="statement",
            target_id=target_id,
            details={"report_category": "wrong_attribution"},
        )
        await uow.commit()

    async with session_factory() as session:
        event = (await session.scalars(select(AuditEventRow))).one()
    assert (event.action, event.actor_id, event.target_id) == (
        "statement.hidden",
        author.id,
        target_id,
    )
    assert event.details == {"report_category": "wrong_attribution"}
    assert event.created_at is not None


async def test_seed_twice_creates_no_duplicates(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    first = await seed_bot_users(uow, now=lambda: NOW)
    second = await seed_bot_users(uow, now=lambda: NOW)

    assert first == list(BOT_HANDLES)
    assert second == []
    async with session_factory() as session:
        bots = await session.scalars(text("SELECT handle FROM app_user WHERE kind = 'bot'"))
        assert sorted(bots) == sorted(BOT_HANDLES)
        events = await session.scalar(
            select(func.count()).where(AuditEventRow.action == "app_user.created")
        )
    assert events == len(BOT_HANDLES)


# --- Concurrency and stale data --------------------------------------------------------------


async def test_revision_records_the_author_of_each_change(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    moderator = AppUser(id=uuid7(), kind=UserKind.ADMIN, handle="moderation_1", created_at=NOW)
    statement, _ = await _stored_statement(uow, author)
    async with uow:
        await uow.users.add(moderator)
        await uow.statements.update(
            replace(statement, visibility=Visibility.HIDDEN_MODERATED),
            ChangeContext(author_id=moderator.id, reason="hidden after a report"),
        )
        await uow.commit()

    first, second = await _revisions(session_factory, statement.id)
    assert (first.author_id, second.author_id) == (author.id, moderator.id)
    assert second.contribution_id is None
    assert (first.data["current_revision"], second.data["current_revision"]) == (1, 2)
    assert second.data["visibility"] == "hidden_moderated"


async def test_statement_update_from_an_outdated_version_is_refused(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    statement, _ = await _stored_statement(uow, author)
    context = ChangeContext(author_id=author.id, reason="correction")
    async with uow:
        await uow.statements.update(replace(statement, text="Première correction."), context)
        await uow.commit()

    async with uow:
        with pytest.raises(ConflictError, match="changed meanwhile"):
            # Still based on revision 1, while revision 2 is stored.
            await uow.statements.update(replace(statement, text="Correction concurrente."), context)

    assert len(await _revisions(session_factory, statement.id)) == 2


async def test_update_compares_with_the_stored_state_not_with_a_cached_one(
    session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    context = ChangeContext(author_id=author.id, reason="registry sync")
    person = a_person(display_name="Nom Initial")
    first, second = SqlUnitOfWork(session_factory), SqlUnitOfWork(session_factory)
    async with first:
        await first.persons.add(person, context)
        await first.commit()

    async with first:
        assert await first.persons.get(person.id) == person  # now cached by this session
        async with second:
            await second.persons.update(replace(person, display_name="Nom Modifié"), context)
            await second.commit()
        # Writing the initial name back is a real change, even if this session still remembers
        # the initial name.
        restored = await first.persons.update(person, context)
        await first.commit()

    assert restored.display_name == "Nom Initial"
    names = [r.data["display_name"] for r in await _revisions(session_factory, person.id)]
    assert names == ["Nom Initial", "Nom Modifié", "Nom Initial"]


async def test_concurrent_updates_get_consecutive_revisions(
    session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    context = ChangeContext(author_id=author.id, reason="registry sync")
    person = a_person()
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.persons.add(person, context)
        await uow.commit()

    async def rename(name: str) -> None:
        async with SqlUnitOfWork(session_factory) as uow:
            await uow.persons.update(replace(person, display_name=name), context)
            await uow.commit()

    await asyncio.gather(rename("Nom A"), rename("Nom B"))

    revisions = await _revisions(session_factory, person.id)
    assert [r.revision for r in revisions] == [1, 2, 3]
    assert {r.data["display_name"] for r in revisions[1:]} == {"Nom A", "Nom B"}


async def test_unit_of_work_cannot_be_entered_twice(uow: SqlUnitOfWork) -> None:
    async with uow:
        with pytest.raises(RuntimeError, match="already open"):
            await uow.__aenter__()


async def test_public_list_is_ordered_and_bounded(uow: SqlUnitOfWork, author: AppUser) -> None:
    person_id = uuid7()
    undated, _ = await _stored_statement(uow, author, person_id=person_id, spoken_at=None)
    older, _ = await _stored_statement(uow, author, person_id=person_id, spoken_at=NOW)
    newer, _ = await _stored_statement(
        uow, author, person_id=person_id, spoken_at=NOW + timedelta(days=1)
    )

    async with uow:
        everything = await uow.statements.list_public_for_person(person_id)
        first_only = await uow.statements.list_public_for_person(person_id, limit=1)
        clamped = await uow.statements.list_public_for_person(person_id, limit=-5)

    # Most recent first; statements without a date come last.
    assert [s.id for s in everything] == [newer.id, older.id, undated.id]
    assert [s.id for s in first_only] == [newer.id]
    assert [s.id for s in clamped] == [newer.id]


async def test_hiding_a_statement_removes_it_from_public_reads_at_once(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    statement, _ = await _stored_statement(uow, author)

    async with uow:
        await uow.statements.update(
            replace(statement, visibility=Visibility.REMOVED_LEGAL),
            ChangeContext(author_id=author.id, reason="legal removal"),
        )
        # Same transaction, before commit.
        assert await uow.statements.get_public(statement.id) is None
        assert await uow.statements.list_public_for_person(statement.person_id) == []


# --- Batches of entries (S37, ADR-0037) -----------------------------------------------------


def _a_contribution(author: AppUser, **overrides: Any) -> Contribution:
    values: dict[str, Any] = {
        "id": uuid7(),
        "contributor_id": author.id,
        "kind": ContributionKind.ADD_STATEMENT,
        "payload": {"format": "paroles.statement/1"},
        "created_at": NOW,
    }
    return Contribution(**(values | overrides))


async def test_a_batch_its_sample_and_the_children_of_its_acceptance_are_stored_and_read_back(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    batch = _a_contribution(
        author,
        kind=ContributionKind.IMPORT_BATCH,
        payload={"format": "paroles.import_batch/1", "licence": "etalab-2.0", "entries": []},
    )
    sample = BatchSample(batch_id=batch.id, seed="graine-exemple", lines=(1, 4, 9), drawn_at=NOW)
    child = _a_contribution(author, status=ContributionStatus.PUBLISHED, batch_id=batch.id)
    async with uow:
        await uow.contributions.add(batch)
        await uow.batch_samples.add(sample)
        await uow.contributions.add(child)
        await uow.commit()

    async with uow:
        assert await uow.contributions.get(batch.id) == batch
        assert await uow.batch_samples.get(batch.id) == sample
        assert await uow.batch_samples.get(child.id) is None
        assert await uow.contributions.get(child.id) == child
    # A sample is drawn once: it is never drawn again nor changed.
    async with uow:
        with pytest.raises(ConflictError):
            await uow.batch_samples.add(replace(sample, seed="autre-graine"))


async def test_a_child_of_a_batch_is_always_a_statement_proposal(
    session_factory: async_sessionmaker[AsyncSession], uow: SqlUnitOfWork, author: AppUser
) -> None:
    batch = _a_contribution(author, kind=ContributionKind.IMPORT_BATCH, payload={})
    async with uow:
        await uow.contributions.add(batch)
        await uow.commit()

    # The entity refuses it too; the database is the last guard.
    async with session_factory() as session:
        with pytest.raises(IntegrityError, match="ck_contribution_batch_of_a_statement"):
            await session.execute(
                text(
                    "INSERT INTO contribution (contributor_id, kind, payload, status, batch_id)"
                    " VALUES (:author, 'add_person', '{}', 'submitted', :batch)"
                ),
                {"author": author.id, "batch": batch.id},
            )
    async with session_factory() as session:
        with pytest.raises(IntegrityError, match="fk_contribution_batch_id_contribution"):
            await session.execute(
                text(
                    "INSERT INTO contribution (contributor_id, kind, payload, status, batch_id)"
                    " VALUES (:author, 'add_statement', '{}', 'submitted', :batch)"
                ),
                {"author": author.id, "batch": uuid7()},
            )


@pytest.mark.parametrize(
    ("kind", "roles", "accepted"),
    [
        (UserKind.ADMIN, ("moderator",), True),
        (UserKind.HUMAN, ("importer",), True),
        (UserKind.HUMAN, (), True),
        (UserKind.HUMAN, ("moderator",), False),  # a moderator is an administrator account
        (UserKind.ADMIN, ("importer",), False),  # an administrator never contributes
        (UserKind.BOT, ("importer",), False),  # a bot imports by the command line
        (UserKind.HUMAN, ("reviewer",), False),  # no role but these two
    ],
)
async def test_a_role_is_only_for_its_kind_of_account(
    uow: SqlUnitOfWork, kind: UserKind, roles: tuple[str, ...], *, accepted: bool
) -> None:
    handle = "bot:exemple-role" if kind is UserKind.BOT else "exemple-role"
    account = AppUser(id=uuid7(), kind=kind, handle=handle, created_at=NOW, roles=roles)

    async with uow:
        if accepted:
            await uow.users.add(account)
            await uow.commit()
            assert await uow.users.get(account.id) == account
        else:
            with pytest.raises(ConflictError, match="ck_app_user_roles_by_kind"):
                await uow.users.add(account)


async def test_a_statement_checked_on_a_sample_may_be_public(
    uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession], author: AppUser
) -> None:
    statement, _ = await _stored_statement(
        uow,
        author,
        layer=DataLayer.COMMUNITY,
        contributor_id=author.id,
        verification_level=VerificationLevel.SAMPLE_CHECKED,
    )
    passage_id = uuid7()
    async with session_factory() as session, session.begin():
        session.add(
            PassageRow(
                id=passage_id,
                statement_id=statement.id,
                person_id=statement.person_id,
                ordinal=0,
                text=statement.text,
                language="fr",
                layer=statement.layer,
                verification_level=statement.verification_level,
                visibility=statement.visibility,
                spoken_at=statement.spoken_at,
                segmenter_version="1",
            )
        )

    async with uow:
        assert await uow.statements.get_public(statement.id) == statement
        listed = await uow.statements.list_public_for_person(statement.person_id)
        assert [found.id for found in listed] == [statement.id]
    async with session_factory() as session:
        assert (await session.get_one(PassageRow, passage_id)).is_searchable is True


# A batch's acceptance holds the gate alone; every other decision shares it (ADR-0037).
async def test_a_gate_held_shared_lets_others_share_and_holds_the_exclusive(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first, second, exclusive = (SqlUnitOfWork(session_factory) for _ in range(3))
    async with first, second:
        await asyncio.wait_for(first.locks.hold_shared((DECISIONS_GATE,)), timeout=5)
        await asyncio.wait_for(second.locks.hold_shared((DECISIONS_GATE,)), timeout=5)

        async def accept() -> None:
            async with exclusive:
                await exclusive.locks.hold((DECISIONS_GATE,))

        waiting = asyncio.create_task(accept())
        await asyncio.sleep(0.3)
        assert not waiting.done()
        await first.rollback()
        await asyncio.sleep(0.2)
        assert not waiting.done()
        await second.rollback()
    await asyncio.wait_for(waiting, timeout=5)
