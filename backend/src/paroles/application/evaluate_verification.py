# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check every case of a half of ``verification_text_v1`` (roadmap S21, ADR-0034 point 20).

Each page is read once, by the reader production uses, and each case is checked against it as a
contribution would be: a tweet as its author's own text, any other page as a page of its
publisher. The evaluation needs no database and no network.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from paroles.domain.enums import CheckResult
from paroles.domain.eval_verification import (
    Layout,
    Outcome,
    VerificationCase,
    VerificationMiss,
    VerificationPage,
)
from paroles.domain.quote_match import Context, TextMatch, verify_text
from paroles.ports.page_reader import PageReader

# A page the reader could not read in time: what the checks give a contribution then.
UNREAD = TextMatch(result=CheckResult.ERROR, code="extraction_timeout")

_OUTCOMES = {
    CheckResult.PASS: Outcome.PASS,
    CheckResult.NEEDS_REVIEW: Outcome.REVIEW,
    CheckResult.FAIL: Outcome.FAIL,
    CheckResult.ERROR: Outcome.ERROR,
}


@dataclass(frozen=True, slots=True)
class CheckedCase:
    case: VerificationCase
    outcome: Outcome
    code: str

    def miss(self) -> VerificationMiss | None:
        if self.outcome is self.case.expected:
            return None
        return VerificationMiss(
            case_id=self.case.case_id,
            category=self.case.category,
            expected=self.case.expected,
            outcome=self.outcome,
            code=self.code,
        )


def _check(reader: PageReader, page: VerificationPage) -> list[CheckedCase]:
    names = (page.person.display_name, *page.person.aliases)
    if page.layout is Layout.TWEET:
        text = reader.read_tweet(page.html)
        context, publisher_kind = Context.AUTHOR_TEXT, None
    else:
        read = reader.read_page(page.html)
        if read is None:
            return [CheckedCase(case, Outcome.ERROR, UNREAD.code) for case in page.cases]
        text, context, publisher_kind = read, Context.PAGE, page.publisher_kind
    checked: list[CheckedCase] = []
    for case in page.cases:
        match = verify_text(
            case.quote, text, context=context, publisher_kind=publisher_kind, names=names
        )
        checked.append(CheckedCase(case, _OUTCOMES[match.result], match.code))
    return checked


def evaluate_verification(
    reader: PageReader, pages: Sequence[VerificationPage]
) -> list[CheckedCase]:
    """Every case of ``pages``, with the outcome the checks give it and their code."""
    return [checked for page in pages for checked in _check(reader, page)]
