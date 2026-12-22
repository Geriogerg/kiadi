# SPDX-License-Identifier: AGPL-3.0-or-later
"""Conversions between ORM rows and domain entities.

The domain never sees SQLAlchemy. ``*_to_domain`` rebuilds an entity (and re-checks its
invariants); ``*_to_row`` builds a new row. Storage-only columns (search vector, embedding,
timestamps set by the database) are not part of the domain and are left untouched.
"""

from paroles.adapters.db.models import (
    AppUserRow,
    BatchSampleRow,
    ContributionEvidenceRow,
    ContributionRow,
    PassageRow,
    PersonAffiliationRow,
    PersonRow,
    PipelineStepRow,
    PublisherRow,
    SourceArchiveRow,
    SourceRow,
    SpeakerAttributionRow,
    StatementRow,
    VerificationCheckRow,
)
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Passage,
    Person,
    PersonAffiliation,
    Publisher,
    Source,
    SourceArchive,
    SpeakerAttribution,
    Statement,
    VerificationCheck,
)
from paroles.domain.ids import (
    ContributionId,
    PassageId,
    PersonId,
    PublisherId,
    SourceId,
    SpeakerAttributionId,
    StatementId,
    TranscriptId,
    UserId,
    VerificationCheckId,
)
from paroles.domain.import_batch import BatchSample
from paroles.domain.verification_queue import ContributionEvidence, PipelineStep


def person_to_domain(row: PersonRow) -> Person:
    return Person(
        id=PersonId(row.id),
        display_name=row.display_name,
        kind=row.kind,
        layer=row.layer,
        wikidata_qid=row.wikidata_qid,
        status=row.status,
        search_aliases=tuple(row.search_aliases),
        match_aliases=tuple(row.match_aliases),
        x_accounts=tuple(row.x_accounts),
        x_accounts_wikidata=tuple(row.x_accounts_wikidata),
        country_codes=tuple(row.country_codes),
        languages=tuple(row.languages),
        an_actor_ref=row.an_actor_ref,
        senat_ref=row.senat_ref,
        is_in_mvp_scope=row.is_in_mvp_scope,
        created_by=None if row.created_by is None else UserId(row.created_by),
        public_figure_basis=row.public_figure_basis,
        affiliations=tuple(affiliation_to_domain(item) for item in row.affiliations),
    )


def affiliation_to_domain(row: PersonAffiliationRow) -> PersonAffiliation:
    return PersonAffiliation(
        org_label=row.org_label,
        org_wikidata_qid=row.org_wikidata_qid,
        role=row.role,
        start_date=row.start_date,
        end_date=row.end_date,
        source=row.source,
        start_precision=row.start_precision,
        end_precision=row.end_precision,
    )


def affiliation_to_row(affiliation: PersonAffiliation) -> PersonAffiliationRow:
    return PersonAffiliationRow(
        org_label=affiliation.org_label,
        org_wikidata_qid=affiliation.org_wikidata_qid,
        role=affiliation.role,
        start_date=affiliation.start_date,
        end_date=affiliation.end_date,
        source=affiliation.source,
        start_precision=affiliation.start_precision,
        end_precision=affiliation.end_precision,
    )


def person_to_row(person: Person) -> PersonRow:
    """Map the person's own columns; the repository writes the affiliation rows."""
    return PersonRow(
        id=person.id,
        display_name=person.display_name,
        kind=person.kind,
        layer=person.layer,
        wikidata_qid=person.wikidata_qid,
        status=person.status,
        search_aliases=list(person.search_aliases),
        match_aliases=list(person.match_aliases),
        x_accounts=list(person.x_accounts),
        x_accounts_wikidata=list(person.x_accounts_wikidata),
        country_codes=list(person.country_codes),
        languages=list(person.languages),
        an_actor_ref=person.an_actor_ref,
        senat_ref=person.senat_ref,
        is_in_mvp_scope=person.is_in_mvp_scope,
        created_by=person.created_by,
        public_figure_basis=person.public_figure_basis,
    )


def publisher_to_domain(row: PublisherRow) -> Publisher:
    return Publisher(
        id=PublisherId(row.id),
        name=row.name,
        domain=row.domain,
        kind=row.kind,
        trust_tier=row.trust_tier,
        wikidata_qid=row.wikidata_qid,
        allowlisted_for_av=row.allowlisted_for_av,
    )


def publisher_to_row(publisher: Publisher) -> PublisherRow:
    return PublisherRow(
        id=publisher.id,
        name=publisher.name,
        domain=publisher.domain,
        kind=publisher.kind,
        trust_tier=publisher.trust_tier,
        wikidata_qid=publisher.wikidata_qid,
        allowlisted_for_av=publisher.allowlisted_for_av,
    )


def source_archive_to_domain(row: SourceArchiveRow) -> SourceArchive:
    return SourceArchive(
        id=row.id,
        source_id=SourceId(row.source_id),
        provider=row.provider,
        status=row.status,
        archive_url=row.archive_url,
        storage_key=row.storage_key,
        sha256=row.sha256,
        captured_at=row.captured_at,
    )


def source_archive_to_row(archive: SourceArchive) -> SourceArchiveRow:
    return SourceArchiveRow(
        id=archive.id,
        source_id=archive.source_id,
        provider=archive.provider,
        status=archive.status,
        archive_url=archive.archive_url,
        storage_key=archive.storage_key,
        sha256=archive.sha256,
        captured_at=archive.captured_at,
    )


def pipeline_step_to_domain(row: PipelineStepRow) -> PipelineStep:
    return PipelineStep(
        id=row.id,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        step=row.step,
        status=row.status,
        attempts=row.attempts,
        updated_at=row.updated_at,
        last_error=row.last_error,
    )


def contribution_evidence_to_domain(row: ContributionEvidenceRow) -> ContributionEvidence:
    return ContributionEvidence(
        contribution_id=ContributionId(row.contribution_id),
        storage_key=row.storage_key,
        sha256=row.sha256,
        final_url=row.final_url,
        captured_at=row.captured_at,
        content_type=row.content_type,
    )


def contribution_evidence_to_row(evidence: ContributionEvidence) -> ContributionEvidenceRow:
    return ContributionEvidenceRow(
        contribution_id=evidence.contribution_id,
        storage_key=evidence.storage_key,
        sha256=evidence.sha256,
        final_url=evidence.final_url,
        captured_at=evidence.captured_at,
        content_type=evidence.content_type,
    )


def batch_sample_to_domain(row: BatchSampleRow) -> BatchSample:
    return BatchSample(
        batch_id=ContributionId(row.batch_id),
        seed=row.seed,
        lines=tuple(row.lines),
        drawn_at=row.drawn_at,
    )


def batch_sample_to_row(sample: BatchSample) -> BatchSampleRow:
    return BatchSampleRow(
        batch_id=sample.batch_id,
        seed=sample.seed,
        lines=list(sample.lines),
        drawn_at=sample.drawn_at,
    )


def source_to_domain(row: SourceRow) -> Source:
    return Source(
        id=SourceId(row.id),
        kind=row.kind,
        canonical_url=row.canonical_url,
        layer=row.layer,
        origin=row.origin,
        publisher_id=None if row.publisher_id is None else PublisherId(row.publisher_id),
        external_id=row.external_id,
        title=row.title,
        published_at=row.published_at,
        published_at_precision=row.published_at_precision,
        language=row.language,
        license=row.license,
        content_hash=row.content_hash,
        retrieved_at=row.retrieved_at,
    )


def source_to_row(source: Source) -> SourceRow:
    return SourceRow(
        id=source.id,
        kind=source.kind,
        canonical_url=source.canonical_url,
        layer=source.layer,
        origin=source.origin,
        publisher_id=source.publisher_id,
        external_id=source.external_id,
        title=source.title,
        published_at=source.published_at,
        published_at_precision=source.published_at_precision,
        language=source.language,
        license=source.license,
        content_hash=source.content_hash,
        retrieved_at=source.retrieved_at,
    )


def statement_to_domain(row: StatementRow) -> Statement:
    return Statement(
        id=StatementId(row.id),
        source_id=SourceId(row.source_id),
        person_id=PersonId(row.person_id),
        text=row.text,
        language=row.language,
        layer=row.layer,
        verification_level=row.verification_level,
        visibility=row.visibility,
        contribution_id=ContributionId(row.contribution_id),
        contributor_id=None if row.contributor_id is None else UserId(row.contributor_id),
        char_start=row.char_start,
        char_end=row.char_end,
        start_ms=row.start_ms,
        end_ms=row.end_ms,
        spoken_at=row.spoken_at,
        spoken_at_precision=row.spoken_at_precision,
        source_record_id=row.source_record_id,
        is_direct_quote=row.is_direct_quote,
        attribution_confidence=row.attribution_confidence,
        current_revision=row.current_revision,
    )


def statement_to_row(statement: Statement) -> StatementRow:
    return StatementRow(
        id=statement.id,
        source_id=statement.source_id,
        person_id=statement.person_id,
        text=statement.text,
        language=statement.language,
        layer=statement.layer,
        verification_level=statement.verification_level,
        visibility=statement.visibility,
        contribution_id=statement.contribution_id,
        contributor_id=statement.contributor_id,
        char_start=statement.char_start,
        char_end=statement.char_end,
        start_ms=statement.start_ms,
        end_ms=statement.end_ms,
        spoken_at=statement.spoken_at,
        spoken_at_precision=statement.spoken_at_precision,
        source_record_id=statement.source_record_id,
        text_sha256=statement.text_sha256,
        is_direct_quote=statement.is_direct_quote,
        attribution_confidence=statement.attribution_confidence,
        current_revision=statement.current_revision,
    )


def passage_to_domain(row: PassageRow) -> Passage:
    return Passage(
        id=PassageId(row.id),
        statement_id=StatementId(row.statement_id),
        person_id=PersonId(row.person_id),
        ordinal=row.ordinal,
        text=row.text,
        language=row.language,
        layer=row.layer,
        verification_level=row.verification_level,
        visibility=row.visibility,
        segmenter_version=row.segmenter_version,
        char_start=row.char_start,
        char_end=row.char_end,
        start_ms=row.start_ms,
        end_ms=row.end_ms,
        prev_passage_id=None if row.prev_passage_id is None else PassageId(row.prev_passage_id),
        next_passage_id=None if row.next_passage_id is None else PassageId(row.next_passage_id),
        spoken_at=row.spoken_at,
    )


def passage_to_row(passage: Passage) -> PassageRow:
    return PassageRow(
        id=passage.id,
        statement_id=passage.statement_id,
        person_id=passage.person_id,
        ordinal=passage.ordinal,
        text=passage.text,
        language=passage.language,
        layer=passage.layer,
        verification_level=passage.verification_level,
        visibility=passage.visibility,
        segmenter_version=passage.segmenter_version,
        char_start=passage.char_start,
        char_end=passage.char_end,
        start_ms=passage.start_ms,
        end_ms=passage.end_ms,
        prev_passage_id=passage.prev_passage_id,
        next_passage_id=passage.next_passage_id,
        spoken_at=passage.spoken_at,
    )


def speaker_attribution_to_domain(row: SpeakerAttributionRow) -> SpeakerAttribution:
    return SpeakerAttribution(
        id=SpeakerAttributionId(row.id),
        transcript_id=TranscriptId(row.transcript_id),
        speaker_label=row.speaker_label,
        role=row.role,
        method=row.method,
        person_id=None if row.person_id is None else PersonId(row.person_id),
        engine=row.engine,
        engine_version=row.engine_version,
        prompt_version=row.prompt_version,
        confidence=row.confidence,
        evidence=row.evidence,
        status=row.status,
        validated_by=None if row.validated_by is None else UserId(row.validated_by),
        validated_at=row.validated_at,
    )


def speaker_attribution_to_row(attribution: SpeakerAttribution) -> SpeakerAttributionRow:
    return SpeakerAttributionRow(
        id=attribution.id,
        transcript_id=attribution.transcript_id,
        speaker_label=attribution.speaker_label,
        role=attribution.role,
        method=attribution.method,
        person_id=attribution.person_id,
        engine=attribution.engine,
        engine_version=attribution.engine_version,
        prompt_version=attribution.prompt_version,
        confidence=attribution.confidence,
        evidence=dict(attribution.evidence),
        status=attribution.status,
        validated_by=attribution.validated_by,
        validated_at=attribution.validated_at,
    )


def contribution_to_domain(row: ContributionRow) -> Contribution:
    return Contribution(
        id=ContributionId(row.id),
        contributor_id=UserId(row.contributor_id),
        kind=row.kind,
        payload=row.payload,
        created_at=row.created_at,
        payload_schema_version=row.payload_schema_version,
        status=row.status,
        target_type=row.target_type,
        target_id=row.target_id,
        decided_at=row.decided_at,
        decision_reason=row.decision_reason,
        batch_id=None if row.batch_id is None else ContributionId(row.batch_id),
    )


def contribution_to_row(contribution: Contribution) -> ContributionRow:
    return ContributionRow(
        id=contribution.id,
        contributor_id=contribution.contributor_id,
        kind=contribution.kind,
        payload=dict(contribution.payload),
        created_at=contribution.created_at,
        payload_schema_version=contribution.payload_schema_version,
        status=contribution.status,
        target_type=contribution.target_type,
        target_id=contribution.target_id,
        decided_at=contribution.decided_at,
        decision_reason=contribution.decision_reason,
        batch_id=contribution.batch_id,
    )


def verification_check_to_domain(row: VerificationCheckRow) -> VerificationCheck:
    return VerificationCheck(
        id=VerificationCheckId(row.id),
        contribution_id=ContributionId(row.contribution_id),
        kind=row.kind,
        result=row.result,
        engine=row.engine,
        engine_version=row.engine_version,
        created_at=row.created_at,
        score=row.score,
        details=row.details,
    )


def verification_check_to_row(check: VerificationCheck) -> VerificationCheckRow:
    return VerificationCheckRow(
        id=check.id,
        contribution_id=check.contribution_id,
        kind=check.kind,
        result=check.result,
        engine=check.engine,
        engine_version=check.engine_version,
        created_at=check.created_at,
        score=check.score,
        details=dict(check.details),
    )


def app_user_to_domain(row: AppUserRow) -> AppUser:
    return AppUser(
        id=UserId(row.id),
        kind=row.kind,
        handle=row.handle,
        created_at=row.created_at,
        roles=tuple(row.roles),
        public_profile=row.public_profile,
        deleted_at=row.deleted_at,
    )


def app_user_to_row(user: AppUser) -> AppUserRow:
    return AppUserRow(
        id=user.id,
        kind=user.kind,
        handle=user.handle,
        created_at=user.created_at,
        roles=list(user.roles),
        public_profile=user.public_profile,
        deleted_at=user.deleted_at,
    )
