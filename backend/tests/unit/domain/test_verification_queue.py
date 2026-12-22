# SPDX-License-Identifier: AGPL-3.0-or-later
"""The queue of the contributions that wait for their checks (roadmap S21, ADR-0034 point 1):
when a step is due again, what a claim, a failure and a decision write, and the locks of a
decision. Fictional words only."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from paroles.domain.enums import PipelineStepStatus, SourceKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.verification_queue import (
    ContributionEvidence,
    PipelineStep,
    RetryPolicy,
    claimed,
    decision_locks,
    done,
    due_at,
    failed,
    quote_fingerprint,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
CREATED = NOW - timedelta(hours=2)
POLICY = RetryPolicy()
MINUTE = timedelta(minutes=1)
CONTRIBUTION = UUID("01900000-0000-7000-8000-000000000001")


def step(status: PipelineStepStatus, attempts: int, *, at: datetime = NOW) -> PipelineStep:
    return PipelineStep(
        id=uuid7(),
        entity_type="contribution",
        entity_id=CONTRIBUTION,
        step="verify",
        status=status,
        attempts=attempts,
        updated_at=at,
    )


# ADR-0034 point 1: a waiting contribution is due at once; a step taken is due again once its
# lease ends (15 min: the worker was killed); a failed one after 1 min, 10 min, 1 h, then 6 h;
# a step done never again.
@pytest.mark.parametrize(
    ("case", "found", "expected"),
    [
        ("never taken", None, CREATED),
        ("taken: its lease", step(PipelineStepStatus.RUNNING, 1), NOW + 15 * MINUTE),
        ("failed once", step(PipelineStepStatus.FAILED, 1), NOW + MINUTE),
        ("failed twice", step(PipelineStepStatus.FAILED, 2), NOW + 10 * MINUTE),
        ("failed three times", step(PipelineStepStatus.FAILED, 3), NOW + 60 * MINUTE),
        ("failed four times", step(PipelineStepStatus.FAILED, 4), NOW + 360 * MINUTE),
        ("failed more: the last pause", step(PipelineStepStatus.FAILED, 9), NOW + 360 * MINUTE),
        ("done", step(PipelineStepStatus.DONE, 2), None),
    ],
)
def test_a_step_is_due_after_its_lease_or_its_pause(
    case: str, found: PipelineStep | None, expected: datetime | None
) -> None:
    assert due_at(found, created_at=CREATED, policy=POLICY) == expected, case


def test_a_claim_names_the_step_it_takes() -> None:
    """The sample of a batch takes one step per line (S37): ``sample:<line>``."""
    first = claimed(None, entity_id=CONTRIBUTION, now=NOW, step_name="sample:4")

    assert (first.entity_type, first.step, first.attempts) == ("contribution", "sample:4", 1)


def test_a_claim_counts_an_attempt_and_a_failure_keeps_only_a_code() -> None:
    first = claimed(None, entity_id=CONTRIBUTION, now=NOW)
    broken = failed(first, "http_503", now=NOW + MINUTE)
    second = claimed(broken, entity_id=CONTRIBUTION, now=NOW + 2 * MINUTE)
    finished = done(second, now=NOW + 3 * MINUTE)

    assert (first.entity_type, first.step) == ("contribution", "verify")
    assert (first.status, first.attempts, first.updated_at) == (
        PipelineStepStatus.RUNNING,
        1,
        NOW,
    )
    assert (broken.status, broken.attempts, broken.last_error) == (
        PipelineStepStatus.FAILED,
        1,
        "http_503",
    )
    # The same row, one more attempt; the last error stays until the step is done.
    assert (second.id, second.attempts, second.last_error) == (first.id, 2, "http_503")
    assert (finished.status, finished.attempts, finished.last_error) == (
        PipelineStepStatus.DONE,
        2,
        None,
    )
    assert finished.updated_at == NOW + 3 * MINUTE


@pytest.mark.parametrize(
    "said", ["Connection refused by 192.0.2.7", "HTTP 503", "", "x" * 65, "a.b", "Timeout"]
)
def test_a_failure_is_never_what_an_exception_said(said: str) -> None:
    with pytest.raises(InvariantViolationError):
        failed(claimed(None, entity_id=CONTRIBUTION, now=NOW), said, now=NOW)


def test_a_policy_has_a_lease_pauses_and_a_last_attempt() -> None:
    assert POLICY.max_attempts == 5
    assert POLICY.lease == 15 * MINUTE
    assert RetryPolicy(lease_s=60, max_attempts=2).lease == MINUTE
    for wrong in ({"lease_s": 0}, {"max_attempts": 0}, {"backoff_s": ()}, {"backoff_s": (0,)}):
        with pytest.raises(InvariantViolationError):
            RetryPolicy(**wrong)  # type: ignore[arg-type]  # each a wrong value


SHA = "a" * 64


# ADR-0034 point 8: a copy keeps its Content-Type as received (S25 decodes it as the worker did);
# a copy kept before migration 0036 has none.
@pytest.mark.parametrize("kept", [None, "text/html; charset=UTF-8", "application/json", "t" * 255])
def test_a_copy_keeps_its_content_type(kept: str | None) -> None:
    evidence = ContributionEvidence(
        contribution_id=ContributionId(uuid7()),
        storage_key=f"kept/{SHA}.gz",
        sha256=SHA,
        final_url="https://journal-fictif.example/a",
        captured_at=NOW,
        content_type=kept,
    )
    assert evidence.content_type == kept


@pytest.mark.parametrize("wrong", ["", "t" * 256])
def test_a_content_type_is_never_empty_nor_longer_than_its_column(wrong: str) -> None:
    with pytest.raises(InvariantViolationError):
        ContributionEvidence(
            contribution_id=ContributionId(uuid7()),
            storage_key=f"kept/{SHA}.gz",
            sha256=SHA,
            final_url="https://journal-fictif.example/a",
            captured_at=NOW,
            content_type=wrong,
        )


TYPED = "Nous ouvrirons douze classes l'été prochain dans le canton."


@pytest.mark.parametrize(
    "same",
    [
        "Nous ouvrirons douze classes l\N{RIGHT SINGLE QUOTATION MARK}été prochain dans le canton.",
        "  nous OUVRIRONS douze classes l'été prochain, dans le canton  ",
        # Accents left out: the same lock, never fewer (the checks tell them apart).
        "Nous ouvrirons douze classes l'ete prochain dans le canton.",
    ],
)
def test_the_fingerprint_of_a_quote_is_its_words(same: str) -> None:
    assert quote_fingerprint(same) == quote_fingerprint(TYPED)
    assert len(quote_fingerprint(TYPED)) == 64


def test_one_word_changes_the_fingerprint() -> None:
    other = "Nous ouvrirons onze classes l'été prochain dans le canton."
    assert quote_fingerprint(other) != quote_fingerprint(TYPED)


# ADR-0034 point 1: the decision takes its locks in one order, whoever decides: the addresses
# of the source (sorted, each once), then the person with the words of the quote.
def test_a_decision_locks_the_source_then_the_words() -> None:
    keys = decision_locks(
        urls=("https://b.example/2", "https://a.example/1", "https://b.example/2"),
        external=None,
        person_qid="Q999999901",
        text=TYPED,
    )
    tweet = decision_locks(
        urls=("https://x.com/compte/status/1",),
        external=(SourceKind.SOCIAL_POST, "1"),
        person_qid="Q999999901",
        text=TYPED,
    )

    assert keys == (
        "source-url:https://a.example/1",
        "source-url:https://b.example/2",
        f"quote:Q999999901:{quote_fingerprint(TYPED)}",
    )
    assert tweet[:2] == ("source-id:social_post:1", "source-url:https://x.com/compte/status/1")


# ADR-0034 points 1 and 6: a decision that may create the publisher of its page locks its domain
# first, so that two new pages of one publisher make it once.
def test_a_decision_locks_the_publisher_first() -> None:
    keys = decision_locks(
        urls=("https://www.journal-fictif.example/a",),
        external=None,
        person_qid="Q999999901",
        text=TYPED,
        publisher_domain="journal-fictif.example",
    )

    assert keys == (
        "publisher:journal-fictif.example",
        "source-url:https://www.journal-fictif.example/a",
        f"quote:Q999999901:{quote_fingerprint(TYPED)}",
    )
