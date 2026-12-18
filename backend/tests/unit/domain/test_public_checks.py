# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a contributor reads of the checks of their contribution (roadmap S21, ADR-0034 points 7,
12 and 17): the checks of its last decision, each with its kind, its result and a code from a
fixed list; never a score, the details, nor a code of the duplicate check but its refusal."""

from datetime import UTC, datetime, timedelta

import pytest

from paroles.domain.entities import VerificationCheck
from paroles.domain.enums import CheckKind, CheckResult
from paroles.domain.ids import ContributionId, VerificationCheckId, uuid7
from paroles.domain.public_checks import PUBLIC_CODES, PublicCheck, public_checks

CONTRIBUTION = ContributionId(uuid7())
DECIDED = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


def check(
    kind: CheckKind,
    result: CheckResult,
    code: str,
    *,
    at: datetime = DECIDED,
    **details: object,
) -> VerificationCheck:
    return VerificationCheck(
        id=VerificationCheckId(uuid7()),
        contribution_id=CONTRIBUTION,
        kind=kind,
        result=result,
        engine="paroles-verifier",
        engine_version="9.9.9+reader",
        created_at=at,
        score=0.5,
        details={"code": code, **details},
    )


def test_only_the_checks_of_the_last_decision_are_shown_in_the_order_of_their_kinds() -> None:
    earlier = DECIDED - timedelta(days=2)
    shown = public_checks(
        [
            check(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, "outside_quotation_marks"),
            check(CheckKind.TEXT_MATCH, CheckResult.FAIL, "not_found", at=earlier),
            check(CheckKind.SCHEMA_VALID, CheckResult.PASS, "valid"),
            check(CheckKind.URL_REACHABLE, CheckResult.ERROR, "robots_disallow", at=earlier),
        ]
    )

    assert shown == (
        PublicCheck(CheckKind.SCHEMA_VALID, CheckResult.PASS, "valid"),
        PublicCheck(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, "outside_quotation_marks"),
    )


def test_nothing_is_shown_before_a_decision() -> None:
    assert public_checks([]) == ()


# Point 7: the duplicate check names statements a contributor may not see (held, moderated,
# removed for a legal reason): only its public refusal is shown.
@pytest.mark.parametrize(
    ("result", "code", "shown"),
    [
        (CheckResult.FAIL, "already_present", True),
        (CheckResult.NEEDS_REVIEW, "overlap", False),
        (CheckResult.PASS, "no_duplicate", False),
    ],
)
def test_the_duplicate_check_is_shown_only_as_its_public_refusal(
    result: CheckResult, code: str, *, shown: bool
) -> None:
    duplicate = check(
        CheckKind.DUPLICATE,
        result,
        code,
        reasons=["removed_legal_overlap"],
        statements=[str(uuid7())],
    )

    found = public_checks([duplicate, check(CheckKind.SCHEMA_VALID, CheckResult.PASS, "valid")])

    expected = (PublicCheck(CheckKind.SCHEMA_VALID, CheckResult.PASS, "valid"),)
    if shown:
        expected = (*expected, PublicCheck(CheckKind.DUPLICATE, result, code))
    assert found == expected


# Point 12: a code that is not on the list is never shown, whatever it is (an internal reason,
# a code a later check adds before the list knows it).
@pytest.mark.parametrize("code", ["held_entry", "removed_legal_overlap", "overlap", "unheard_of"])
def test_a_code_that_is_not_public_is_shown_as_none(code: str) -> None:
    assert public_checks([check(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, code)]) == (
        PublicCheck(CheckKind.TEXT_MATCH, CheckResult.NEEDS_REVIEW, None),
    )


# What the checks of S21 store and a contributor may read: why the words were found or not,
# what the page was, what the fetch met, who the person is.
@pytest.mark.parametrize(
    "code",
    [
        # the text (domain/quote_match.py, application/verify_entry.py, the worker)
        "verbatim",
        "not_found",
        "not_found_partial_page",
        "near_match",
        "accents",
        "too_short",
        "partial_sentence",
        "outside_quotation_marks",
        "across_quotations",
        "incise",
        "incise_removed",
        "question_turn",
        "elided",
        "final_mark",
        "outside_article",
        "paywalled",
        "unreadable",
        "no_text",
        "extraction_timeout",
        "page_not_found",
        "could_not_be_checked",
        "transcription_not_connected",
        "tweet_reader_not_connected",
        # the page and its fetch (adapters/web/fetch.py)
        "reachable",
        "forbidden",
        "http_status",
        "robots_disallow",
        "redirected_elsewhere",
        "too_many_redirects",
        "not_text",
        "too_large",
        "bad_encoding",
        "private_address",
        "unsupported_address",
        "x_address",
        # the rest of the decision
        "valid",
        "x_address_not_a_tweet",
        "registered",
        "unknown_publisher",
        "plain_http",
        "staged",
        "not_staged",
        "active_person",
        "person_not_active",
        "already_present",
        # a tweet, read through oEmbed (application/verify_entry.py, ADR-0034 point 14)
        "tweet_not_found",
        "tweet_forbidden",
        "tweet_no_embed",
        "tweet_day_unread",
        "tweet_day_disagrees",
        "tweet_unavailable",
        "checked_account",
        "wikidata_account",
        "other_account",
        "retweet",
        "author_not_established",
        "quoted_in_tweet",
    ],
)
def test_the_codes_of_the_checks_are_public(code: str) -> None:
    assert code in PUBLIC_CODES


def test_no_internal_code_is_public() -> None:
    internal = {
        "overlap",
        "no_duplicate",
        "removed_legal_overlap",
        "moderated_overlap",
        "other_person",
        "extends_public",
        "held_entry",
    }

    assert not internal & PUBLIC_CODES
