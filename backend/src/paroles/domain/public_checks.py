# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a contributor reads of the checks of their contribution (roadmap S21, ADR-0034
points 7, 12 and 17). Pure, no I/O.

The checks of its last decision only, each with its kind, its result and its code when the code
is on the list below; never a score, the details (the method, the reader, the statements a
duplicate rests on), nor an internal code. The duplicate check is shown only when it refuses
the words as already public on their source: its other outcomes rest on statements the
contributor may not see (held, hidden or removed by moderation).
"""

from collections.abc import Iterable
from dataclasses import dataclass

from paroles.domain.duplicates import ALREADY_PRESENT
from paroles.domain.entities import VerificationCheck
from paroles.domain.enums import CheckKind, CheckResult

# The codes a contributor may read: why the words were found or not, what the page was, what its
# fetch met, who the person is. Any other code is shown as none (a check added later says its
# codes here when it is built).
PUBLIC_CODES: frozenset[str] = frozenset(
    {
        # The words on the page (domain/quote_match.py) and how the page was read.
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
        # The fetch of the page (a refusal or a page that is gone; adapters/web/fetch.py).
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
        # The entry, its publisher, the copy of the page, the person, the same words public.
        "valid",
        "x_address_not_a_tweet",
        "registered",
        "unknown_publisher",
        "plain_http",
        "staged",
        "not_staged",
        "active_person",
        "person_not_active",
        ALREADY_PRESENT,
        # A tweet, read through oEmbed (ADR-0034 point 14): what X answered, its day, its words,
        # who wrote it. ``tweet_reader_not_connected`` above stays: checks stored before keep it.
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
    }
)


@dataclass(frozen=True, slots=True)
class PublicCheck:
    """A check as its contributor reads it."""

    kind: CheckKind
    result: CheckResult
    code: str | None  # None: a code that is not on the list


_KIND_ORDER = {kind: rank for rank, kind in enumerate(CheckKind)}


def _shown(check: VerificationCheck) -> bool:
    if check.kind is not CheckKind.DUPLICATE:
        return True
    return check.result is CheckResult.FAIL and check.details.get("code") == ALREADY_PRESENT


def _public_code(check: VerificationCheck) -> str | None:
    code = check.details.get("code")
    return code if isinstance(code, str) and code in PUBLIC_CODES else None


def public_checks(checks: Iterable[VerificationCheck]) -> tuple[PublicCheck, ...]:
    """The checks of the last decision among ``checks`` (those of one contribution), as its
    contributor reads them, in the order of their kinds; none before a decision."""
    found = tuple(checks)
    if not found:
        return ()
    last = max(check.created_at for check in found)
    shown = sorted(
        (check for check in found if check.created_at == last and _shown(check)),
        key=lambda check: _KIND_ORDER[check.kind],
    )
    return tuple(PublicCheck(check.kind, check.result, _public_code(check)) for check in shown)
