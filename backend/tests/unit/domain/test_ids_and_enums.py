# SPDX-License-Identifier: AGPL-3.0-or-later
import time
from enum import StrEnum
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain import enums
from paroles.domain.ids import uuid7

RFC_4122_VARIANT = "specified in RFC 4122"
MAX_TIMESTAMP_MS = (1 << 48) - 1


def _timestamp_ms(value: UUID) -> int:
    return value.int >> 80


def test_uuid7_has_version_7_and_rfc_variant() -> None:
    value = uuid7()

    assert isinstance(value, UUID)
    assert value.version == 7
    assert value.variant == RFC_4122_VARIANT


def test_uuid7_embeds_the_current_time() -> None:
    before = time.time_ns() // 1_000_000
    value = uuid7()
    after = time.time_ns() // 1_000_000

    assert before <= _timestamp_ms(value) <= after


@given(timestamp_ms=st.integers(min_value=0, max_value=MAX_TIMESTAMP_MS))
def test_uuid7_round_trips_the_given_timestamp(timestamp_ms: int) -> None:
    value = uuid7(timestamp_ms)

    assert _timestamp_ms(value) == timestamp_ms
    assert value.version == 7
    assert value.variant == RFC_4122_VARIANT


@given(
    earlier=st.integers(min_value=0, max_value=MAX_TIMESTAMP_MS - 1),
    gap=st.integers(min_value=1, max_value=10_000),
)
def test_uuid7_sorts_by_time(earlier: int, gap: int) -> None:
    later = min(earlier + gap, MAX_TIMESTAMP_MS)

    assert uuid7(earlier) < uuid7(later)
    assert str(uuid7(earlier)) < str(uuid7(later))


def test_uuid7_values_are_unique_within_one_millisecond() -> None:
    assert len({uuid7(1_700_000_000_000) for _ in range(1000)}) == 1000


@pytest.mark.parametrize("timestamp_ms", [-1, MAX_TIMESTAMP_MS + 1])
def test_uuid7_rejects_out_of_range_timestamps(timestamp_ms: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        uuid7(timestamp_ms)


# The vocabularies of docs/03-architecture.md §3.4 and §3.7, written out independently.
EXPECTED_VALUES = {
    enums.DataLayer: {"curated", "community"},
    enums.PersonKind: {"politician", "scientist", "intellectual", "other"},
    enums.PersonStatus: {"active", "proposed", "rejected"},
    enums.DatePrecision: {"day", "month", "year"},
    enums.PublisherKind: {
        "official",
        "parliament",
        "media",
        "podcast",
        "social_platform",
        "other",
    },
    enums.TrustTier: {"official", "identified_media", "unverified"},
    enums.SourceKind: {
        "speech_text",
        "parliament_record",
        "audio",
        "video",
        "press_article",
        "social_post",
    },
    enums.OriginKind: {"bulk_import", "contribution"},
    enums.ArchiveProvider: {"wayback", "internal_snapshot"},
    # A copy kept past its retention is deleted; its row stays, "expired" (S21, ADR-0034 9).
    enums.ArchiveStatus: {"pending", "ok", "failed", "expired"},
    enums.SpeakerRole: {"subject", "interviewer", "other_guest", "unknown"},
    enums.AttributionMethod: {"text_cues", "voiceprint", "metadata", "manual"},
    enums.AttributionStatus: {"proposed", "validated", "rejected"},
    enums.VerificationLevel: {
        "official",
        "auto_verified",
        "quote_found_unrated_source",
        "unverifiable",
        "human_verified",
        # A statement of a batch a moderator accepted on the reading of a sample (S37).
        "sample_checked",
        "pending",
        "rejected",
    },
    enums.Visibility: {"public", "hidden_pending", "hidden_moderated", "removed_legal"},
    enums.StanceLabel: {"supports", "contradicts", "nuanced", "off_topic"},
    enums.StanceFlag: {
        "reported_speech",
        "irony_suspected",
        "conditional",
        "question",
        "negation_scope",
    },
    enums.ContributionKind: {
        "add_person",
        "add_source",
        "add_statement",
        "correct_statement",
        "fix_attribution",
        "add_context",
        "import_batch",
    },
    enums.ContributionStatus: {
        "submitted",
        "auto_checking",
        "auto_rejected",
        "awaiting_review",
        "published",
        "rejected",
        "under_dispute",
        "hidden_moderated",
        "withdrawn",
    },
    enums.CheckKind: {
        "schema_valid",
        "url_reachable",
        "text_match",
        "asr_match",
        "archive_created",
        "duplicate",
        "publisher_allowlist",
        "speaker_identity",
        "public_figure",
    },
    enums.CheckResult: {"pass", "fail", "needs_review", "error"},
    enums.UserKind: {"human", "bot", "admin"},
    enums.LinkPurpose: {"sign_up", "login"},
    enums.ReportCategory: {
        "defamation",
        "wrong_attribution",
        "out_of_context",
        "not_a_quote",
        "privacy",
        "private_person",
        "fake_or_deepfake",
        "copyright",
        "other_illegal",
        "other",
    },
    enums.ReportTargetType: {"statement", "passage"},
    enums.ReportStatus: {"received", "acknowledged", "in_review", "actioned", "rejected"},
    enums.ModerationActionKind: {
        "hide",
        "restore",
        "remove_legal",
        "relabel",
        "correct_attribution",
        # S25: decisions on contributions and notices, and on appeals.
        "approve",
        "reject",
        "reject_report",
        "uphold",
    },
    enums.DecisionTarget: {"statement", "contribution", "report"},
    enums.Attestation: {"read_at_source", "persons_words"},
    # S25c: an appeal waits for its answer, or is closed by it or withdrawn; a moderator keeps a
    # feedback for the evaluation or dismisses it.
    enums.AppealStatus: {"open", "upheld", "reversed", "withdrawn"},
    enums.FeedbackOutcome: {"kept", "dismissed"},
    enums.ReplyStatus: {"received", "verified", "published", "refused"},
    enums.ReplyCapacity: {"person", "representative"},
    enums.LlmPurpose: {"stance", "summary", "topics"},
    enums.LlmOutcome: {"ok", "invalid_output", "failed"},
    # One step of a pipeline for one entity, such as the checks of a contribution (S21).
    enums.PipelineStepStatus: {"running", "failed", "done"},
}


@pytest.mark.parametrize("enum_type", list(EXPECTED_VALUES), ids=lambda e: e.__name__)
def test_enum_values_match_the_documented_vocabulary(enum_type: type[StrEnum]) -> None:
    assert {member.value for member in enum_type} == EXPECTED_VALUES[enum_type]


def test_every_enum_of_the_module_is_covered() -> None:
    defined = {
        value
        for value in vars(enums).values()
        if isinstance(value, type) and issubclass(value, StrEnum) and value is not StrEnum
    }

    assert defined == set(EXPECTED_VALUES)


def test_enum_members_are_plain_strings() -> None:
    assert enums.DataLayer.CURATED == "curated"
    assert f"{enums.VerificationLevel.AUTO_VERIFIED}" == "auto_verified"
