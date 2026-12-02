# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.contribution import (
    CheckOutcome,
    ContributionEvent,
    PublicationDecision,
    decide_publication,
    transition,
)
from paroles.domain.enums import CheckKind as K
from paroles.domain.enums import CheckResult as R
from paroles.domain.enums import ContributionStatus as S
from paroles.domain.enums import DataLayer, TrustTier, VerificationLevel, Visibility

COMMUNITY = DataLayer.COMMUNITY
CURATED = DataLayer.CURATED

OK = CheckOutcome(K.SCHEMA_VALID, R.PASS)
REACHABLE = CheckOutcome(K.URL_REACHABLE, R.PASS)
TEXT_FOUND = CheckOutcome(K.TEXT_MATCH, R.PASS)
ARCHIVED = CheckOutcome(K.ARCHIVE_CREATED, R.PASS)

PUBLISHED_AS = {
    level: PublicationDecision(S.PUBLISHED, level, Visibility.PUBLIC) for level in VerificationLevel
}
REVIEW = PublicationDecision(
    S.AWAITING_REVIEW, VerificationLevel.PENDING, Visibility.HIDDEN_PENDING
)
REFUSED = PublicationDecision(
    S.AUTO_REJECTED, VerificationLevel.REJECTED, Visibility.HIDDEN_PENDING
)


# One case per row of the ADR-0009 publication matrix (community layer).
@pytest.mark.parametrize(
    ("row", "trust_tier", "checks", "expected"),
    [
        (
            "1. quote found, archive created, known publisher",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, REACHABLE, TEXT_FOUND, ARCHIVED],
            PUBLISHED_AS[VerificationLevel.AUTO_VERIFIED],
        ),
        (
            "1. same, official site",
            TrustTier.OFFICIAL,
            [OK, REACHABLE, TEXT_FOUND, ARCHIVED],
            PUBLISHED_AS[VerificationLevel.AUTO_VERIFIED],
        ),
        (
            "1. same, audio matched by ASR",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, CheckOutcome(K.ASR_MATCH, R.PASS), ARCHIVED],
            PUBLISHED_AS[VerificationLevel.AUTO_VERIFIED],
        ),
        (
            "2. quote found, unknown publisher",
            TrustTier.UNVERIFIED,
            [OK, REACHABLE, TEXT_FOUND, ARCHIVED],
            PUBLISHED_AS[VerificationLevel.QUOTE_FOUND_UNRATED_SOURCE],
        ),
        (
            "2. quote found, known publisher but no archive",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, REACHABLE, TEXT_FOUND, CheckOutcome(K.ARCHIVE_CREATED, R.ERROR)],
            PUBLISHED_AS[VerificationLevel.QUOTE_FOUND_UNRATED_SOURCE],
        ),
        (
            "3. verification impossible: page behind a login",
            TrustTier.UNVERIFIED,
            [OK, CheckOutcome(K.URL_REACHABLE, R.FAIL)],
            PUBLISHED_AS[VerificationLevel.UNVERIFIABLE],
        ),
        (
            "3. verification impossible: media could not be fetched",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, REACHABLE, CheckOutcome(K.ASR_MATCH, R.ERROR)],
            PUBLISHED_AS[VerificationLevel.UNVERIFIABLE],
        ),
        (
            "4. contradiction: page readable, quote absent",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, REACHABLE, CheckOutcome(K.TEXT_MATCH, R.FAIL), ARCHIVED],
            REVIEW,
        ),
        (
            "4. contradiction: transcript differs",
            TrustTier.OFFICIAL,
            [OK, REACHABLE, CheckOutcome(K.ASR_MATCH, R.FAIL), ARCHIVED],
            REVIEW,
        ),
        (
            "4. contradiction: another speaker",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, TEXT_FOUND, ARCHIVED, CheckOutcome(K.SPEAKER_IDENTITY, R.FAIL)],
            REVIEW,
        ),
        (
            "5. no URL or uploaded file",
            TrustTier.UNVERIFIED,
            [CheckOutcome(K.SCHEMA_VALID, R.FAIL)],
            REFUSED,
        ),
        (
            "5. private individual",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, TEXT_FOUND, ARCHIVED, CheckOutcome(K.PUBLIC_FIGURE, R.FAIL)],
            REFUSED,
        ),
    ],
)
def test_community_matrix(
    row: str, trust_tier: TrustTier, checks: list[CheckOutcome], expected: PublicationDecision
) -> None:
    assert decide_publication(COMMUNITY, trust_tier, checks) == expected, row


@pytest.mark.parametrize(
    ("case", "trust_tier", "checks", "expected"),
    [
        (
            "official import, every check passed",
            TrustTier.OFFICIAL,
            [OK, CheckOutcome(K.DUPLICATE, R.PASS), CheckOutcome(K.PUBLISHER_ALLOWLIST, R.PASS)],
            PUBLISHED_AS[VerificationLevel.OFFICIAL],
        ),
        (
            "official import, one check errored",
            TrustTier.OFFICIAL,
            [OK, CheckOutcome(K.ARCHIVE_CREATED, R.ERROR)],
            REVIEW,
        ),
        (
            "podcast import: attribution is validated by a person",
            TrustTier.IDENTIFIED_MEDIA,
            [OK, CheckOutcome(K.ASR_MATCH, R.PASS), ARCHIVED],
            REVIEW,
        ),
        ("duplicate import", TrustTier.OFFICIAL, [OK, CheckOutcome(K.DUPLICATE, R.FAIL)], REFUSED),
    ],
)
def test_curated_layer(
    case: str, trust_tier: TrustTier, checks: list[CheckOutcome], expected: PublicationDecision
) -> None:
    assert decide_publication(CURATED, trust_tier, checks) == expected, case


@pytest.mark.parametrize("layer", list(DataLayer))
def test_fails_closed_without_a_passed_schema_check(layer: DataLayer) -> None:
    assert decide_publication(layer, TrustTier.OFFICIAL, []) == REVIEW
    assert decide_publication(layer, TrustTier.OFFICIAL, [TEXT_FOUND, ARCHIVED]) == REVIEW


@pytest.mark.parametrize("layer", list(DataLayer))
def test_a_check_asking_for_review_holds_the_contribution(layer: DataLayer) -> None:
    checks = [OK, TEXT_FOUND, ARCHIVED, CheckOutcome(K.SPEAKER_IDENTITY, R.NEEDS_REVIEW)]

    assert decide_publication(layer, TrustTier.OFFICIAL, checks) == REVIEW


def test_refusal_wins_over_contradiction() -> None:
    checks = [CheckOutcome(K.SCHEMA_VALID, R.FAIL), CheckOutcome(K.TEXT_MATCH, R.FAIL)]

    assert decide_publication(COMMUNITY, TrustTier.OFFICIAL, checks) == REFUSED


def test_a_failed_check_is_not_cancelled_by_a_passed_duplicate() -> None:
    checks = [OK, TEXT_FOUND, CheckOutcome(K.TEXT_MATCH, R.FAIL), ARCHIVED]

    assert decide_publication(COMMUNITY, TrustTier.OFFICIAL, checks) == REVIEW


outcomes = st.builds(CheckOutcome, st.sampled_from(list(K)), st.sampled_from(list(R)))


@given(
    layer=st.sampled_from(list(DataLayer)),
    trust_tier=st.sampled_from(list(TrustTier)),
    checks=st.lists(outcomes, max_size=12),
)
def test_properties_hold_for_any_combination_of_checks(
    layer: DataLayer, trust_tier: TrustTier, checks: list[CheckOutcome]
) -> None:
    decision = decide_publication(layer, trust_tier, checks)
    failed = {check.kind for check in checks if check.result is R.FAIL}

    # The decision is always an arrow that leaves `auto_checking` in the state machine.
    assert transition(S.AUTO_CHECKING, decision.event) is decision.status
    assert decision.event in {
        ContributionEvent.AUTO_REJECT,
        ContributionEvent.AUTO_PUBLISH,
        ContributionEvent.SEND_TO_REVIEW,
    }
    # Public exactly when published; never public while pending or rejected.
    assert (decision.visibility is Visibility.PUBLIC) == (decision.status is S.PUBLISHED)
    if decision.status is S.PUBLISHED:
        assert decision.verification_level not in {
            VerificationLevel.PENDING,
            VerificationLevel.REJECTED,
            VerificationLevel.HUMAN_VERIFIED,
        }
        # A contradicted or refused contribution is never published.
        assert not failed & {
            K.TEXT_MATCH,
            K.ASR_MATCH,
            K.SPEAKER_IDENTITY,
            K.SCHEMA_VALID,
            K.PUBLIC_FIGURE,
            K.DUPLICATE,
        }
        assert CheckOutcome(K.SCHEMA_VALID, R.PASS) in checks
    # The "official" label is reserved for curated imports of official sources.
    if decision.verification_level is VerificationLevel.OFFICIAL:
        assert layer is DataLayer.CURATED
        assert trust_tier is TrustTier.OFFICIAL
    # Order of the checks does not matter.
    assert decide_publication(layer, trust_tier, list(reversed(checks))) == decision
