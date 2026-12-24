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
from enum import StrEnum

from paroles.domain.duplicates import ALREADY_PRESENT
from paroles.domain.entities import VerificationCheck
from paroles.domain.enums import CheckKind, CheckResult


class PublicCheckCode(StrEnum):
    """The codes a contributor may read: why the words were found or not, what the page was,
    what its fetch met, who the person is. Any other code is shown as none (a check added later
    says its codes here when it is built). The site says each in plain French (roadmap S24)."""

    # The words on the page (domain/quote_match.py) and how the page was read.
    VERBATIM = "verbatim"
    NOT_FOUND = "not_found"
    NOT_FOUND_PARTIAL_PAGE = "not_found_partial_page"
    NEAR_MATCH = "near_match"
    ACCENTS = "accents"
    TOO_SHORT = "too_short"
    PARTIAL_SENTENCE = "partial_sentence"
    OUTSIDE_QUOTATION_MARKS = "outside_quotation_marks"
    ACROSS_QUOTATIONS = "across_quotations"
    INCISE = "incise"
    INCISE_REMOVED = "incise_removed"
    QUESTION_TURN = "question_turn"
    ELIDED = "elided"
    FINAL_MARK = "final_mark"
    OUTSIDE_ARTICLE = "outside_article"
    PAYWALLED = "paywalled"
    UNREADABLE = "unreadable"
    NO_TEXT = "no_text"
    EXTRACTION_TIMEOUT = "extraction_timeout"
    PAGE_NOT_FOUND = "page_not_found"
    COULD_NOT_BE_CHECKED = "could_not_be_checked"
    TRANSCRIPTION_NOT_CONNECTED = "transcription_not_connected"
    TWEET_READER_NOT_CONNECTED = "tweet_reader_not_connected"
    # The fetch of the page (a refusal or a page that is gone; adapters/web/fetch.py).
    REACHABLE = "reachable"
    FORBIDDEN = "forbidden"
    HTTP_STATUS = "http_status"
    ROBOTS_DISALLOW = "robots_disallow"
    REDIRECTED_ELSEWHERE = "redirected_elsewhere"
    TOO_MANY_REDIRECTS = "too_many_redirects"
    NOT_TEXT = "not_text"
    TOO_LARGE = "too_large"
    BAD_ENCODING = "bad_encoding"
    PRIVATE_ADDRESS = "private_address"
    UNSUPPORTED_ADDRESS = "unsupported_address"
    X_ADDRESS = "x_address"
    # The entry, its publisher, the copy of the page, the person, the same words public.
    VALID = "valid"
    X_ADDRESS_NOT_A_TWEET = "x_address_not_a_tweet"
    RECORDING_ADDRESS_NOT_A_RECORDING = "recording_address_not_a_recording"  # S22
    REGISTERED = "registered"
    UNKNOWN_PUBLISHER = "unknown_publisher"
    PLAIN_HTTP = "plain_http"
    STAGED = "staged"
    NOT_STAGED = "not_staged"
    ACTIVE_PERSON = "active_person"
    PERSON_NOT_ACTIVE = "person_not_active"
    ALREADY_PRESENT = "already_present"  # domain/duplicates.py, ALREADY_PRESENT
    # A tweet, read through oEmbed (ADR-0034 point 14): what X answered, its day, its words,
    # who wrote it. ``tweet_reader_not_connected`` above stays: checks stored before keep it.
    TWEET_NOT_FOUND = "tweet_not_found"
    TWEET_FORBIDDEN = "tweet_forbidden"
    TWEET_NO_EMBED = "tweet_no_embed"
    TWEET_DAY_UNREAD = "tweet_day_unread"
    TWEET_DAY_DISAGREES = "tweet_day_disagrees"
    TWEET_UNAVAILABLE = "tweet_unavailable"
    CHECKED_ACCOUNT = "checked_account"
    WIKIDATA_ACCOUNT = "wikidata_account"
    OTHER_ACCOUNT = "other_account"
    RETWEET = "retweet"
    AUTHOR_NOT_ESTABLISHED = "author_not_established"
    QUOTED_IN_TWEET = "quoted_in_tweet"


PUBLIC_CODES: frozenset[str] = frozenset(code.value for code in PublicCheckCode)


@dataclass(frozen=True, slots=True)
class PublicCheck:
    """A check as its contributor reads it."""

    kind: CheckKind
    result: CheckResult
    code: PublicCheckCode | None  # None: a code that is not on the list


_KIND_ORDER = {kind: rank for rank, kind in enumerate(CheckKind)}


def _shown(check: VerificationCheck) -> bool:
    if check.kind is not CheckKind.DUPLICATE:
        return True
    return check.result is CheckResult.FAIL and check.details.get("code") == ALREADY_PRESENT


def _public_code(check: VerificationCheck) -> PublicCheckCode | None:
    code = check.details.get("code")
    return PublicCheckCode(code) if isinstance(code, str) and code in PUBLIC_CODES else None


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
