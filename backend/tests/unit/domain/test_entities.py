# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from typing import Any

import pytest

from paroles.domain.contribution import CheckOutcome, ContributionEvent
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
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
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
from paroles.domain.errors import DomainError, InvalidTransition, InvariantViolationError
from paroles.domain.ids import uuid7

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
NAIVE = datetime(2026, 12, 1, 12, 0)  # noqa: DTZ001 (naive on purpose)


# Synthetic data only: no real person, publisher or quote.
def person(**overrides: Any) -> Person:
    values: dict[str, Any] = {
        "id": uuid7(),
        "display_name": "Personne Exemple",
        "kind": PersonKind.POLITICIAN,
        "layer": DataLayer.CURATED,
        "wikidata_qid": "Q1234567",
        "country_codes": ("FR",),
        "languages": ("fr",),
    }
    return Person(**(values | overrides))


def publisher(**overrides: Any) -> Publisher:
    values: dict[str, Any] = {
        "id": uuid7(),
        "name": "Éditeur Exemple",
        "domain": "exemple.example",
        "kind": PublisherKind.MEDIA,
        "trust_tier": TrustTier.IDENTIFIED_MEDIA,
    }
    return Publisher(**(values | overrides))


def source(**overrides: Any) -> Source:
    values: dict[str, Any] = {
        "id": uuid7(),
        "kind": SourceKind.SPEECH_TEXT,
        "canonical_url": "https://exemple.example/discours/1",
        "layer": DataLayer.CURATED,
        "origin": OriginKind.BULK_IMPORT,
        "published_at": NOW,
        "published_at_precision": DatePrecision.DAY,
    }
    return Source(**(values | overrides))


def statement(**overrides: Any) -> Statement:
    values: dict[str, Any] = {
        "id": uuid7(),
        "source_id": uuid7(),
        "person_id": uuid7(),
        "text": "Texte d'exemple, entièrement synthétique.",
        "language": "fr",
        "layer": DataLayer.CURATED,
        "verification_level": VerificationLevel.OFFICIAL,
        "visibility": Visibility.PUBLIC,
        "contribution_id": uuid7(),
    }
    return Statement(**(values | overrides))


def passage(**overrides: Any) -> Passage:
    values: dict[str, Any] = {
        "id": uuid7(),
        "statement_id": uuid7(),
        "person_id": uuid7(),
        "ordinal": 0,
        "text": "Texte d'exemple.",
        "language": "fr",
        "layer": DataLayer.CURATED,
        "verification_level": VerificationLevel.OFFICIAL,
        "visibility": Visibility.PUBLIC,
        "segmenter_version": "1",
    }
    return Passage(**(values | overrides))


def contribution(**overrides: Any) -> Contribution:
    values: dict[str, Any] = {
        "id": uuid7(),
        "contributor_id": uuid7(),
        "kind": ContributionKind.ADD_STATEMENT,
        "payload": {"source_url": "https://exemple.example/discours/1"},
        "created_at": NOW,
    }
    return Contribution(**(values | overrides))


def check(**overrides: Any) -> VerificationCheck:
    values: dict[str, Any] = {
        "id": uuid7(),
        "contribution_id": uuid7(),
        "kind": CheckKind.TEXT_MATCH,
        "result": CheckResult.PASS,
        "engine": "fuzzy-match",
        "engine_version": "1",
        "created_at": NOW,
    }
    return VerificationCheck(**(values | overrides))


def user(**overrides: Any) -> AppUser:
    values: dict[str, Any] = {
        "id": uuid7(),
        "kind": UserKind.HUMAN,
        "handle": "exemple_42",
        "created_at": NOW,
    }
    return AppUser(**(values | overrides))


FACTORIES = [person, publisher, source, statement, passage, contribution, check, user]


@pytest.mark.parametrize("factory", FACTORIES, ids=lambda f: f.__name__)
def test_valid_entities_are_built_and_immutable(factory: Any) -> None:
    entity = factory()

    with pytest.raises(FrozenInstanceError):
        entity.id = uuid7()
    assert not hasattr(entity, "__dict__")  # slotted


def test_invariant_errors_are_domain_errors() -> None:
    assert issubclass(InvariantViolationError, DomainError)


# --- Statement -------------------------------------------------------------------------------


def test_statement_is_always_a_direct_quote() -> None:
    assert statement().is_direct_quote is True
    with pytest.raises(InvariantViolationError, match="direct quote"):
        statement(is_direct_quote=False)


@pytest.mark.parametrize("language", ["fr", "en", "de", "fr-FR", "pt-BR", "zh-Hant", "oc"])
def test_statement_accepts_bcp47_looking_languages(language: str) -> None:
    assert statement(language=language).language == language


@pytest.mark.parametrize("language", ["", "FR", "français", "f", "fr_FR", "fr-", "fr FR"])
def test_statement_rejects_other_language_values(language: str) -> None:
    with pytest.raises(InvariantViolationError, match="BCP-47"):
        statement(language=language)


def test_community_statement_must_name_its_contributor() -> None:
    with pytest.raises(InvariantViolationError, match="contributor"):
        statement(layer=DataLayer.COMMUNITY)

    contributor_id = uuid7()
    built = statement(layer=DataLayer.COMMUNITY, contributor_id=contributor_id)
    assert built.contributor_id == contributor_id


def test_audio_video_span_needs_start_before_end() -> None:
    assert statement(start_ms=0, end_ms=1500).end_ms == 1500
    for start_ms, end_ms in [(1500, 1500), (2000, 1500), (-1, 10)]:
        with pytest.raises(InvariantViolationError, match="start < end"):
            statement(start_ms=start_ms, end_ms=end_ms)


@pytest.mark.parametrize("span", [{"start_ms": 10}, {"end_ms": 10}, {"char_start": 3}])
def test_span_bounds_go_together(span: dict[str, int]) -> None:
    with pytest.raises(InvariantViolationError, match="go together"):
        statement(**span)


def test_text_span_needs_start_before_end() -> None:
    assert statement(char_start=0, char_end=12).char_end == 12
    with pytest.raises(InvariantViolationError, match="start < end"):
        statement(char_start=12, char_end=3)


@pytest.mark.parametrize("level", [VerificationLevel.PENDING, VerificationLevel.REJECTED])
def test_pending_or_rejected_statement_is_never_public(level: VerificationLevel) -> None:
    with pytest.raises(InvariantViolationError, match="never public"):
        statement(verification_level=level, visibility=Visibility.PUBLIC)

    hidden = statement(verification_level=level, visibility=Visibility.HIDDEN_PENDING)
    assert hidden.visibility is Visibility.HIDDEN_PENDING


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"text": "   "}, "text must not be empty"),
        ({"spoken_at": NAIVE}, "timezone-aware"),
        ({"attribution_confidence": 1.2}, "between 0 and 1"),
        ({"current_revision": 0}, "starts at 1"),
    ],
)
def test_statement_other_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        statement(**overrides)


# --- Passage ---------------------------------------------------------------------------------


@pytest.mark.parametrize("level", [VerificationLevel.PENDING, VerificationLevel.REJECTED])
def test_passage_of_pending_or_rejected_statement_is_not_searchable(
    level: VerificationLevel,
) -> None:
    with pytest.raises(InvariantViolationError, match="never searchable"):
        passage(verification_level=level)
    assert (
        passage(verification_level=level, visibility=Visibility.HIDDEN_PENDING).is_searchable
        is False
    )


def test_unverifiable_passage_is_public_but_not_searchable() -> None:
    # Option A (ADR-0009): `is_searchable` is the default search; the opt-in search for
    # unverifiable content reads public passages instead.
    unverifiable = passage(
        verification_level=VerificationLevel.UNVERIFIABLE, layer=DataLayer.COMMUNITY
    )

    assert unverifiable.is_public is True
    assert unverifiable.is_searchable is False
    assert passage().is_searchable is True
    hidden = passage(visibility=Visibility.HIDDEN_MODERATED)
    assert hidden.is_public is False
    assert hidden.is_searchable is False


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"ordinal": -1}, "ordinal"),
        ({"text": ""}, "text must not be empty"),
        ({"language": "FR"}, "BCP-47"),
        ({"start_ms": 5, "end_ms": 5}, "start < end"),
        ({"segmenter_version": " "}, "segmenter_version must not be empty"),
    ],
)
def test_passage_other_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        passage(**overrides)


# --- Person, Publisher, Source ---------------------------------------------------------------


def test_only_a_proposed_person_may_lack_a_wikidata_qid() -> None:
    with pytest.raises(InvariantViolationError, match="proposed"):
        person(wikidata_qid=None)

    proposed = person(wikidata_qid=None, status=PersonStatus.PROPOSED, layer=DataLayer.COMMUNITY)
    assert proposed.wikidata_qid is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"wikidata_qid": "1234"}, "Q42"),
        ({"wikidata_qid": "Q0"}, "Q42"),
        ({"display_name": " "}, "display_name"),
        ({"country_codes": ("fr",)}, "ISO 3166-1"),
        ({"country_codes": ("FRA",)}, "ISO 3166-1"),
        ({"languages": ("French",)}, "BCP-47"),
        ({"x_accounts": ("@compte_fictif",)}, "X account"),
        ({"x_accounts_wikidata": ("compte fictif",)}, "X account"),
        ({"x_accounts_wikidata": ("compte_bien_trop_long",)}, "X account"),
    ],
)
def test_person_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        person(**overrides)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": ""}, "name must not be empty"),
        ({"domain": "Exemple.example"}, "host name"),
        ({"domain": "https://exemple.example"}, "host name"),
        ({"domain": "localhost"}, "host name"),
        ({"wikidata_qid": "42"}, "Q42"),
    ],
)
def test_publisher_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        publisher(**overrides)


@pytest.mark.parametrize(
    "url", ["", "exemple.example/page", "ftp://exemple.example/x", "file:///c/x.mp3", "https://"]
)
def test_source_needs_an_absolute_http_url(url: str) -> None:
    with pytest.raises(InvariantViolationError, match="http"):
        source(canonical_url=url)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"language": "FR"}, "BCP-47"),
        ({"published_at": NAIVE}, "timezone-aware"),
        ({"retrieved_at": NAIVE}, "timezone-aware"),
    ],
)
def test_source_other_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        source(**overrides)


def archive(**overrides: Any) -> SourceArchive:
    fields: dict[str, Any] = {
        "id": uuid7(),
        "source_id": uuid7(),
        "provider": ArchiveProvider.WAYBACK,
        "status": ArchiveStatus.OK,
        "archive_url": "https://web.archive.org/web/2026/https://exemple.example/1",
        "captured_at": NOW,
    } | overrides
    return SourceArchive(**fields)


def test_only_a_wayback_copy_has_a_public_url() -> None:
    wayback = archive()
    internal = archive(provider=ArchiveProvider.INTERNAL_SNAPSHOT, storage_key="private/1.zst")

    assert wayback.public_url == wayback.archive_url
    assert internal.archive_url is not None
    assert internal.public_url is None


def test_archive_capture_time_is_timezone_aware() -> None:
    with pytest.raises(InvariantViolationError, match="timezone-aware"):
        archive(captured_at=NAIVE)


# --- Contribution, VerificationCheck, AppUser ------------------------------------------------


def test_contribution_starts_submitted_and_follows_the_state_machine() -> None:
    submitted = contribution()
    checking = submitted.apply(ContributionEvent.START_AUTO_CHECKS)
    published = checking.apply(ContributionEvent.AUTO_PUBLISH)

    assert submitted.status is ContributionStatus.SUBMITTED  # the original is untouched
    assert checking.status is ContributionStatus.AUTO_CHECKING
    assert published.status is ContributionStatus.PUBLISHED
    assert published.id == submitted.id
    with pytest.raises(InvalidTransition):
        submitted.apply(ContributionEvent.AUTO_PUBLISH)


def test_contribution_payload_cannot_change_after_creation() -> None:
    original = {"source_url": "https://exemple.example/discours/1"}
    built = contribution(payload=original)
    original["source_url"] = "https://autre.example/"

    assert built.payload["source_url"] == "https://exemple.example/discours/1"
    with pytest.raises(TypeError):
        built.payload["extra"] = 1  # type: ignore[index]


@pytest.mark.parametrize(
    "kind",
    [
        ContributionKind.CORRECT_STATEMENT,
        ContributionKind.FIX_ATTRIBUTION,
        ContributionKind.ADD_CONTEXT,
    ],
)
def test_contributions_that_modify_a_record_need_a_target(kind: ContributionKind) -> None:
    with pytest.raises(InvariantViolationError, match="needs a target"):
        contribution(kind=kind)
    assert contribution(kind=kind, target_type="statement", target_id=uuid7()).kind is kind


# S37 (ADR-0037): a batch's accepted lines are each a proposal of a statement that names it.
@pytest.mark.parametrize(
    "kind", [kind for kind in ContributionKind if kind is not ContributionKind.ADD_STATEMENT]
)
def test_only_a_statement_proposal_belongs_to_a_batch(kind: ContributionKind) -> None:
    batch = uuid7()
    target = (
        {"target_type": "statement", "target_id": uuid7()}
        if kind
        in {
            ContributionKind.CORRECT_STATEMENT,
            ContributionKind.FIX_ATTRIBUTION,
            ContributionKind.ADD_CONTEXT,
        }
        else {}
    )

    with pytest.raises(InvariantViolationError, match="batch"):
        contribution(kind=kind, batch_id=batch, **target)
    assert contribution(batch_id=batch).batch_id == batch
    assert contribution().batch_id is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"target_type": "statement"}, "go together"),
        ({"target_id": uuid7()}, "go together"),
        ({"payload_schema_version": 0}, "starts at 1"),
        ({"created_at": NAIVE}, "timezone-aware"),
        ({"decided_at": NAIVE}, "timezone-aware"),
    ],
)
def test_contribution_other_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        contribution(**overrides)


def test_verification_check_exposes_its_outcome_and_freezes_details() -> None:
    built = check(score=0.97, details={"matched_chars": 120})

    assert built.outcome == CheckOutcome(CheckKind.TEXT_MATCH, CheckResult.PASS)
    with pytest.raises(TypeError):
        built.details["matched_chars"] = 0  # type: ignore[index]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"engine": ""}, "engine must not be empty"),
        ({"engine_version": " "}, "engine_version"),
        ({"score": -0.1}, "between 0 and 1"),
        ({"created_at": NAIVE}, "timezone-aware"),
    ],
)
def test_verification_check_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        check(**overrides)


def test_bot_handles_carry_the_bot_prefix() -> None:
    assert user(kind=UserKind.BOT, handle="bot:vie-publique").handle == "bot:vie-publique"
    with pytest.raises(InvariantViolationError, match="reserved for bots"):
        user(kind=UserKind.BOT, handle="vie-publique")
    with pytest.raises(InvariantViolationError, match="reserved for bots"):
        user(kind=UserKind.HUMAN, handle="bot:imposteur")


@pytest.mark.parametrize("handle", ["a", "Majuscule", "avec espace", "@arobase", "x" * 40, ""])
def test_user_handle_format(handle: str) -> None:
    with pytest.raises(InvariantViolationError, match="handle"):
        user(handle=handle)


@pytest.mark.parametrize("field_name", ["created_at", "deleted_at"])
def test_user_timestamps_are_timezone_aware(field_name: str) -> None:
    with pytest.raises(InvariantViolationError, match="timezone-aware"):
        user(**{field_name: NAIVE})


# --- Affiliations of a person ---------------------------------------------------------------


def affiliation(**overrides: Any) -> PersonAffiliation:
    values: dict[str, Any] = {"org_label": "Parti Exemple", "role": "member"}
    return PersonAffiliation(**(values | overrides))


def test_affiliation_defaults() -> None:
    value = affiliation()

    assert value.source == "wikidata"
    assert (value.org_wikidata_qid, value.start_date, value.end_date) == (None, None, None)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"org_label": " "}, "org_label"),
        ({"source": ""}, "source"),
        ({"org_wikidata_qid": "2000001"}, "org_wikidata_qid"),
        ({"org_wikidata_qid": "Q0"}, "org_wikidata_qid"),
    ],
)
def test_affiliation_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        affiliation(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"start_date": date(2022, 1, 1)},
        {"end_date": date(2022, 1, 1)},
        {"start_precision": DatePrecision.YEAR},
        {"end_precision": DatePrecision.DAY},
    ],
)
def test_affiliation_date_and_precision_go_together(overrides: dict[str, Any]) -> None:
    with pytest.raises(InvariantViolationError, match="go together"):
        affiliation(**overrides)


@pytest.mark.parametrize(
    ("precision", "stored", "shown"),
    [
        (DatePrecision.DAY, date(2016, 4, 6), "2016-04-06"),
        (DatePrecision.MONTH, date(2016, 4, 1), "2016-04"),
        (DatePrecision.YEAR, date(2016, 1, 1), "2016"),
    ],
)
def test_affiliation_never_keeps_or_shows_more_than_is_known(
    precision: DatePrecision, stored: date, shown: str
) -> None:
    value = affiliation(
        start_date=date(2016, 4, 6),
        start_precision=precision,
        end_date=date(2016, 4, 6),
        end_precision=precision,
    )

    assert (value.start_date, value.end_date) == (stored, stored)
    assert (value.start_display(), value.end_display()) == (shown, shown)


def test_affiliation_without_dates_shows_none() -> None:
    assert (affiliation().start_display(), affiliation().end_display()) == (None, None)


def test_the_same_date_at_two_precisions_is_not_the_same_affiliation() -> None:
    exact = affiliation(start_date=date(2016, 1, 1), start_precision=DatePrecision.DAY)
    vague = affiliation(start_date=date(2016, 1, 1), start_precision=DatePrecision.YEAR)

    assert exact != vague
    one, other = person(affiliations=(exact, vague)), person(affiliations=(vague, exact))
    assert one.affiliations == other.affiliations
    assert len(one.affiliations) == 2


def test_affiliation_keeps_dates_as_the_directory_gives_them() -> None:
    value = affiliation(
        start_date=date(2022, 1, 1),
        start_precision=DatePrecision.DAY,
        end_date=date(2021, 1, 1),
        end_precision=DatePrecision.DAY,
    )

    assert value.end_date is not None
    assert value.start_date is not None
    assert value.end_date < value.start_date


def test_attribution_uses_the_display_name_and_curated_aliases_only() -> None:
    value = person(
        display_name="Personne Exemple",
        search_aliases=("P. Exemple", "Surnom Non Vérifié"),
        match_aliases=("Exemple (P.)",),
    )

    assert value.attribution_names() == ("Personne Exemple", "Exemple (P.)")
    assert not set(value.search_aliases) & set(value.attribution_names())


def test_person_without_curated_alias_is_matched_on_its_display_name_only() -> None:
    value = person(display_name="Personne Exemple", search_aliases=("P. Exemple",))

    assert value.attribution_names() == ("Personne Exemple",)


# R09 (review m-07): the record names the speaker; the official ID alone decided who spoke.
def speaker() -> Person:
    return person(
        display_name="Élise Exemple",
        match_aliases=("Élise d'Exemple",),
        search_aliases=("Lili Exemple",),
    )


@pytest.mark.parametrize(
    "label",
    [
        "Mme Élise Exemple",
        "M. Élise Exemple",
        "Élise Exemple",
        "Mme Élise Exemple (EX)",  # her group
        "Mme Élise Exemple, rapporteure",  # her function
        "Mme Élise Exemple,",
        "MME ELISE   EXEMPLE",  # case, accents and spacing
        "Mme Élise d’Exemple",  # a curated alias, the record's apostrophe
    ],
)
def test_a_speaker_label_names_a_person_by_an_attribution_name(label: str) -> None:
    assert speaker().is_named(label)


@pytest.mark.parametrize(
    "label",
    [
        "Mme Lili Exemple",  # a search alias: never
        "Mme Élise Autre",
        "Mme la rapporteure",
        "Mme la présidente",
        "",
    ],
)
def test_a_speaker_label_without_an_attribution_name_names_nobody(label: str) -> None:
    assert not speaker().is_named(label)


@pytest.mark.parametrize("field", ["search_aliases", "match_aliases"])
def test_person_refuses_an_empty_alias(field: str) -> None:
    with pytest.raises(InvariantViolationError, match="alias"):
        person(**{field: ("P. Exemple", " ")})


def test_person_keeps_its_affiliations_in_one_order() -> None:
    first = affiliation(
        org_label="Parti A", start_date=date(2010, 1, 1), start_precision=DatePrecision.YEAR
    )
    second = affiliation(
        org_label="Parti A", start_date=date(2015, 1, 1), start_precision=DatePrecision.YEAR
    )
    undated = affiliation(org_label="Parti A")
    manual = affiliation(org_label="Collectif", source="registry")
    seat = affiliation(org_label="Assemblée Exemple", role="position")

    one = person(affiliations=(seat, second, manual, undated, first))
    other = person(id=one.id, affiliations=(first, undated, manual, second, seat))

    assert one == other
    assert one.affiliations == (manual, undated, first, second, seat)
    assert Person.ordered([second, first]) == (first, second)


# --- Speaker attribution ---------------------------------------------------------------------


def attribution(**overrides: Any) -> SpeakerAttribution:
    values: dict[str, Any] = {
        "id": uuid7(),
        "transcript_id": uuid7(),
        "speaker_label": "SPEAKER_01",
        "person_id": uuid7(),
        "role": SpeakerRole.SUBJECT,
        "method": AttributionMethod.TEXT_CUES,
        "engine": "llm-exemple",
        "engine_version": "2026-11",
        "prompt_version": "attribution_v1",
        "confidence": 0.8,
        "evidence": {"cue": "présentation par l'animateur"},
    }
    return SpeakerAttribution(**(values | overrides))


def test_attribution_starts_as_a_proposal_and_freezes_its_evidence() -> None:
    built = attribution()

    assert built.status is AttributionStatus.PROPOSED
    with pytest.raises(TypeError):
        built.evidence["cue"] = "autre"  # type: ignore[index]


@pytest.mark.parametrize("method", [AttributionMethod.MANUAL, AttributionMethod.METADATA])
def test_manual_or_metadata_attribution_needs_no_engine(method: AttributionMethod) -> None:
    built = attribution(method=method, engine=None, engine_version=None, prompt_version=None)

    assert built.engine is None


def test_validated_attribution_names_who_validated_it() -> None:
    built = attribution(status=AttributionStatus.VALIDATED, validated_by=uuid7(), validated_at=NOW)

    assert built.status is AttributionStatus.VALIDATED


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"speaker_label": " "}, "speaker_label must not be empty"),
        ({"engine": None}, "names its engine"),
        ({"method": AttributionMethod.VOICEPRINT, "engine_version": " "}, "names its engine"),
        ({"confidence": 1.5}, "between 0 and 1"),
        ({"status": AttributionStatus.VALIDATED}, "names who validated it"),
        (
            {"status": AttributionStatus.VALIDATED, "validated_by": uuid7()},
            "names who validated it",
        ),
        ({"validated_at": NAIVE}, "timezone-aware"),
    ],
)
def test_attribution_invariants(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        attribution(**overrides)


# --- Dates with their precision, text hash (ADR-0011) -------------------------------------------

JAN_1 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"spoken_at": NOW}, "go together"),
        ({"spoken_at_precision": DatePrecision.DAY}, "go together"),
        ({"spoken_at": NOW, "spoken_at_precision": DatePrecision.MONTH}, "more than is known"),
        (
            {
                "spoken_at": datetime(2026, 12, 1, tzinfo=UTC),
                "spoken_at_precision": DatePrecision.YEAR,
            },
            "more than is known",
        ),
        (
            {
                "spoken_at": datetime(2026, 1, 1, 9, 0, tzinfo=UTC),
                "spoken_at_precision": DatePrecision.YEAR,
            },
            "more than is known",
        ),
    ],
)
def test_statement_date_and_its_precision_go_together(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        statement(**overrides)


@pytest.mark.parametrize(
    ("spoken_at", "precision", "shown"),
    [
        (JAN_1, DatePrecision.YEAR, "2026"),
        (datetime(2026, 4, 1, tzinfo=UTC), DatePrecision.MONTH, "2026-04"),
        (NOW, DatePrecision.DAY, "2026-12-01"),
        (None, None, None),
    ],
)
def test_statement_date_is_shown_only_as_far_as_it_is_known(
    spoken_at: datetime | None, precision: DatePrecision | None, shown: str | None
) -> None:
    built = statement(spoken_at=spoken_at, spoken_at_precision=precision)

    assert built.spoken_display() == shown


def test_statement_knows_the_sha256_of_its_text() -> None:
    built = statement(text="Texte d'exemple.")

    assert built.text_sha256 == hashlib.sha256(b"Texte d'exemple.").hexdigest()


def test_statement_record_id_is_never_blank() -> None:
    with pytest.raises(InvariantViolationError, match="source_record_id"):
        statement(source_record_id="  ")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"published_at_precision": None}, "go together"),
        ({"published_at": None}, "go together"),
        ({"published_at": NOW, "published_at_precision": DatePrecision.YEAR}, "more than is known"),
    ],
)
def test_source_date_and_its_precision_go_together(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        source(**overrides)


def test_source_date_is_shown_only_as_far_as_it_is_known() -> None:
    built = source(published_at=JAN_1, published_at_precision=DatePrecision.YEAR)

    assert built.published_display() == "2026"
    assert source(published_at=None, published_at_precision=None).published_display() is None
