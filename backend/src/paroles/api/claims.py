# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test a hypothesis against a person's words (roadmap S11, ADR-0010, ADR-0018).

``POST /v1/claims/search`` records a search and its passages; ``GET /v1/claims/{id}/stream``
classifies them and sends each batch as server-sent events, then the conclusion (computed by
code), the summary and what was examined; ``GET /v1/claims/{id}`` reads the stored result back
for a share link. No response is to be indexed, and the hypothesis is never echoed in an error.
"""

import time
from collections.abc import AsyncIterable, AsyncIterator
from datetime import date, datetime
from http import HTTPStatus
from typing import Annotated, Any, Literal, Self
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from paroles.api.deps import get_client_fingerprint, get_search_claim, get_settings_of, no_index
from paroles.api.errors import RetryLaterError, problem_responses
from paroles.api.recordings import MediaSpanOut, moment_out
from paroles.api.security import ClientSlots
from paroles.application.search_claim import (
    ClaimDone,
    ClaimEvent,
    ClaimFailed,
    ClaimStats,
    ConclusionReached,
    PassageClassified,
    Progress,
    SearchClaim,
    SummaryMissing,
    SummaryReady,
    UnclassifiedReason,
)
from paroles.domain.claims import ClaimQuery, filters_as_dict
from paroles.domain.conclusion import CONCLUSION_VERSION, Conclusion
from paroles.domain.enums import DataLayer, SourceKind, StanceFlag, StanceLabel, VerificationLevel
from paroles.domain.errors import (
    ConfigurationError,
    MethodChangedError,
    NotFoundError,
    RateLimitedError,
)
from paroles.domain.hypothesis import has_hidden_characters, normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PersonId, TopicId
from paroles.domain.search import SearchFilters
from paroles.domain.summary import Summary
from paroles.settings import Settings

logger = structlog.get_logger(__name__)

# The longest hypothesis accepted before normalization: bounds the work of reading it.
_RAW_MAX_CHARS = 2000
HYPOTHESIS_MIN_CHARS = 3


# The headers a search answers with, as the generated client reads them.
_METHOD_VERSION = {
    "X-Method-Version": {
        "description": "The version of the search method: models, prompts and settings.",
        "schema": {"type": "string"},
    }
}
_LOCATION = {
    "Location": {
        "description": "Where the result of the search lives.",
        "schema": {"type": "string"},
    }
}

# The stream of a search: its events are declared by ``ClaimStreamEvent`` (``api/openapi.py``).
STREAM_PATH = "/{query_id}/stream"

# Search results are never indexed: shared links are opaque, pages are ``noindex``.
router = APIRouter(prefix="/v1/claims", tags=["claims"], dependencies=[Depends(no_index)])


class FiltersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_unverifiable: bool = False
    spoken_from: date | None = None
    spoken_to: date | None = None
    source_kinds: list[SourceKind] = []
    topic_ids: list[UUID] = []

    @model_validator(mode="after")
    def _dates_in_order(self) -> Self:
        if self.spoken_from and self.spoken_to and self.spoken_to < self.spoken_from:
            raise ValueError("spoken_to must not be before spoken_from")
        return self

    def to_domain(self) -> SearchFilters:
        return SearchFilters(
            include_unverifiable=self.include_unverifiable,
            spoken_from=self.spoken_from,
            spoken_to=self.spoken_to,
            source_kinds=frozenset(self.source_kinds),
            topic_ids=frozenset(TopicId(topic) for topic in self.topic_ids),
        )


class ClaimSearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    person_id: UUID
    hypothesis: str = Field(max_length=_RAW_MAX_CHARS)
    filters: FiltersIn = FiltersIn()


class ClaimSearchOut(BaseModel):
    query_id: UUID
    stream_url: str
    result_url: str
    method_version: str


class PassageSourceOut(BaseModel):
    """Where a passage of a search comes from (a statement page shows its ``SourceOut``)."""

    kind: SourceKind
    url: str
    title: str | None
    publisher: str | None
    license: str | None  # the licence of the source's text: etalab-2.0 for the Assemblée


class SpanOut(BaseModel):
    start: int
    end: int


class ClaimPassageOut(BaseModel):
    """A passage at its rank, with its label; ``unclassified`` says why it has none
    (``budget``, ``error``, ``unavailable``, or ``pending`` in a stored result)."""

    rank: int
    passage_id: UUID
    statement_id: UUID
    text: str
    language: str
    spoken: str | None  # only the known parts: 2026, 2026-11 or 2026-11-26
    layer: DataLayer
    verification_level: VerificationLevel
    contributor: str | None
    contributor_profile: bool  # whether the site shows the contributor's page (S24, S25)
    source: PassageSourceOut
    # The moment of the words in an audio or a video (S22); never a text's, even with a span.
    moment: MediaSpanOut | None
    label: StanceLabel | None
    confidence: float | None
    evidence: SpanOut | None
    flags: list[StanceFlag]
    cached: bool
    unclassified: UnclassifiedReason | None
    error: str | None  # the classifier's error code, never its text


class ProgressOut(BaseModel):
    classified: int
    total: int


class CountsOut(BaseModel):
    supports: int
    contradicts: int
    nuanced: int
    off_topic: int


class ConclusionOut(BaseModel):
    """Computed by code from the labels shown, never written by a model (ADR-0010)."""

    majority: StanceLabel | None  # None: as many passages for as against
    share_percent: int
    counts: CountsOut
    formula: str


class SentenceOut(BaseModel):
    text: str
    passage_ids: list[UUID]


class SummaryOut(BaseModel):
    """Every sentence cites its passages; ``reason`` says why there is no summary."""

    sentences: list[SentenceOut]
    reason: SummaryMissing | None
    cached: bool


class StatsOut(BaseModel):
    examined: int
    off_topic: int
    unclassified: dict[UnclassifiedReason, int]
    source_kinds: dict[SourceKind, int]
    missing: int  # passages of the search hidden or cut again since: no longer shown


class DoneOut(BaseModel):
    stats: StatsOut
    method: dict[str, Any]
    method_version: str


class ErrorOut(BaseModel):
    """Why the stream stopped: the provider refused every request (``classifier_refused``), or
    something unplanned happened (``internal``). What was classified before is kept."""

    code: Literal["classifier_refused", "internal"]


# The events of the claim stream (roadmap R05). Each one leaves as a server-sent event: its name
# on the ``event:`` line, its data as JSON on the ``data:`` line.


class PassageClassifiedEvent(BaseModel):
    event: Literal["passage_classified"]
    data: ClaimPassageOut


class ProgressEvent(BaseModel):
    event: Literal["progress"]
    data: ProgressOut


class ConclusionEvent(BaseModel):
    event: Literal["conclusion"]
    data: ConclusionOut | None  # null: too few passages bear on the hypothesis to conclude


class SummaryEvent(BaseModel):
    event: Literal["summary"]
    data: SummaryOut


class DoneEvent(BaseModel):
    event: Literal["done"]
    data: DoneOut


class ErrorEvent(BaseModel):
    event: Literal["error"]
    data: ErrorOut


class ClaimStreamEvent(
    RootModel[
        Annotated[
            PassageClassifiedEvent
            | ProgressEvent
            | ConclusionEvent
            | SummaryEvent
            | DoneEvent
            | ErrorEvent,
            Field(discriminator="event"),
        ]
    ]
):
    """An event of the claim stream, its ``data`` read as JSON: the passages batch by batch,
    each batch followed by ``progress``; then ``conclusion``, ``summary`` and ``done``; or
    ``error``, which ends the stream."""


class ClaimOut(BaseModel):
    query_id: UUID
    person_id: UUID
    hypothesis: str
    filters: dict[str, Any]
    created_at: datetime | None
    passages: list[ClaimPassageOut]
    conclusion: ConclusionOut | None
    summary: SummaryOut | None
    stats: StatsOut
    method: dict[str, Any]
    method_version: str


def _passage(item: PassageClassified) -> ClaimPassageOut:
    card, result = item.card, item.result
    passage = card.passage
    return ClaimPassageOut(
        rank=item.rank,
        passage_id=passage.id,
        statement_id=passage.statement_id,
        text=passage.text,
        language=passage.language,
        spoken=card.spoken,
        layer=passage.layer,
        verification_level=passage.verification_level,
        contributor=card.contributor,
        contributor_profile=card.contributor_profile,
        source=PassageSourceOut(
            kind=card.source_kind,
            url=card.source_url,
            title=card.source_title,
            publisher=card.publisher,
            license=card.source_license,
        ),
        moment=moment_out(card.source_kind, passage.start_ms, passage.end_ms),
        label=item.label,
        confidence=None if result is None else result.confidence,
        evidence=(
            None
            if result is None or result.evidence is None
            else SpanOut(start=result.evidence.start, end=result.evidence.end)
        ),
        flags=[] if result is None else list(result.flags),
        cached=item.cached,
        unclassified=item.unclassified,
        error=item.error,
    )


def _conclusion(conclusion: Conclusion | None) -> ConclusionOut | None:
    if conclusion is None:
        return None
    counts = conclusion.counts
    return ConclusionOut(
        majority=conclusion.majority,
        share_percent=conclusion.share_percent,
        counts=CountsOut(
            supports=counts.supports,
            contradicts=counts.contradicts,
            nuanced=counts.nuanced,
            off_topic=counts.off_topic,
        ),
        formula=CONCLUSION_VERSION,
    )


def _summary(summary: Summary | None, reason: SummaryMissing | None, *, cached: bool) -> SummaryOut:
    sentences = [] if summary is None else summary.sentences
    return SummaryOut(
        sentences=[
            SentenceOut(text=sentence.text, passage_ids=list(sentence.passage_ids))
            for sentence in sentences
        ],
        reason=reason,
        cached=cached,
    )


def _stats(stats: ClaimStats) -> StatsOut:
    return StatsOut(
        examined=stats.examined,
        off_topic=stats.off_topic,
        unclassified=stats.unclassified,
        source_kinds=stats.source_kinds,
        missing=stats.missing,
    )


def _sent(event: ClaimStreamEvent) -> ServerSentEvent:
    """The event as it leaves: what the contract declares, and nothing else."""
    named = event.root
    if named.data is None:  # no conclusion: an explicit null, as every event carries its data
        return ServerSentEvent(event=named.event, raw_data="null")
    return ServerSentEvent(event=named.event, data=named.data)


def _declared(event: ClaimEvent) -> ClaimStreamEvent:
    match event:
        case PassageClassified():
            return ClaimStreamEvent(
                PassageClassifiedEvent(event="passage_classified", data=_passage(event))
            )
        case Progress(classified, total):
            return ClaimStreamEvent(
                ProgressEvent(
                    event="progress", data=ProgressOut(classified=classified, total=total)
                )
            )
        case ConclusionReached(conclusion):
            return ClaimStreamEvent(
                ConclusionEvent(event="conclusion", data=_conclusion(conclusion))
            )
        case SummaryReady(summary, reason, cached):
            return ClaimStreamEvent(
                SummaryEvent(event="summary", data=_summary(summary, reason, cached=cached))
            )
        case ClaimDone(stats, method):
            done = DoneOut(
                stats=_stats(stats), method=method.as_dict(), method_version=method.digest
            )
            return ClaimStreamEvent(DoneEvent(event="done", data=done))
        case ClaimFailed(code):
            return ClaimStreamEvent(ErrorEvent(event="error", data=ErrorOut(code=code)))


@router.post(
    "/search",
    status_code=HTTPStatus.ACCEPTED,
    responses={
        HTTPStatus.ACCEPTED: {"headers": {**_LOCATION, **_METHOD_VERSION}},
        **problem_responses(
            HTTPStatus.NOT_FOUND,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.TOO_MANY_REQUESTS,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def search_claim(
    body: ClaimSearchIn,
    response: Response,
    claims: Annotated[SearchClaim, Depends(get_search_claim)],
    settings: Annotated[Settings, Depends(get_settings_of)],
    fingerprint: Annotated[str, Depends(get_client_fingerprint)],
) -> ClaimSearchOut:
    """Record a search: its best passages for the hypothesis. Then open its stream."""
    if has_hidden_characters(body.hypothesis):
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="The hypothesis holds invisible or unassigned characters.",
        )
    length = len(normalize_hypothesis(body.hypothesis))
    if not HYPOTHESIS_MIN_CHARS <= length <= settings.hypothesis_max_chars:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=(
                f"The hypothesis must hold {HYPOTHESIS_MIN_CHARS} to "
                f"{settings.hypothesis_max_chars} characters."
            ),
        )
    try:
        query = await claims.submit(
            PersonId(body.person_id),
            body.hypothesis,
            body.filters.to_domain(),
            fingerprint=fingerprint,
        )
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail="No such person.") from None
    except RateLimitedError as limited:
        raise RetryLaterError(
            "Too many searches: try again later.", limited.retry_after_s
        ) from None
    except ConfigurationError:
        logger.exception("claim_search_unavailable")
        raise HTTPException(
            HTTPStatus.SERVICE_UNAVAILABLE, detail="The search index is not ready."
        ) from None
    result_url = f"{router.prefix}/{query.id}"
    response.headers["Location"] = result_url
    response.headers["X-Method-Version"] = query.method.digest
    return ClaimSearchOut(
        query_id=query.id,
        stream_url=f"{result_url}/stream",
        result_url=result_url,
        method_version=query.method.digest,
    )


# What a client refused for its open streams is told to wait: one of them soon ends.
_BUSY_RETRY_S = 5


async def _stream_place(
    request: Request, fingerprint: Annotated[str, Depends(get_client_fingerprint)]
) -> AsyncIterator[None]:
    """One of the client's places for an open stream, held until the stream ends or the client
    leaves (roadmap S16): a stream keeps a database connection and pays a model."""
    places: ClientSlots = request.app.state.stream_slots
    if not places.take(fingerprint):
        raise RetryLaterError("Too many searches at once: wait for one to end.", _BUSY_RETRY_S)
    try:
        yield
    finally:
        places.release(fingerprint)


async def _streamable(
    query_id: UUID,
    response: Response,
    claims: Annotated[SearchClaim, Depends(get_search_claim)],
    fingerprint: Annotated[str, Depends(get_client_fingerprint)],
    _place: Annotated[None, Depends(_stream_place)],  # first: a refused stream counts nowhere
) -> ClaimQuery:
    """The search to stream, checked before the stream starts: once started, it is a 200.
    Opened again while passages are left to classify, it counts as a search (roadmap R07)."""
    try:
        query = await claims.streamable(ClaimQueryId(query_id), fingerprint=fingerprint)
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail="No such search.") from None
    except MethodChangedError:
        raise HTTPException(
            HTTPStatus.CONFLICT,
            detail="The search method changed since this search: search again.",
        ) from None
    except RateLimitedError as limited:
        raise RetryLaterError(
            "Too many searches: try again later.", limited.retry_after_s
        ) from None
    response.headers["X-Method-Version"] = query.method.digest
    return query


@router.get(
    STREAM_PATH,
    response_class=EventSourceResponse,
    responses={
        HTTPStatus.OK: {"headers": _METHOD_VERSION},
        **problem_responses(
            HTTPStatus.NOT_FOUND,
            HTTPStatus.CONFLICT,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.TOO_MANY_REQUESTS,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def stream_claim(
    query: Annotated[ClaimQuery, Depends(_streamable)],
    claims: Annotated[SearchClaim, Depends(get_search_claim)],
) -> AsyncIterable[ServerSentEvent]:
    """The passages classified batch by batch, then the conclusion, the summary and ``done``
    (or ``error``)."""
    started = time.perf_counter()
    first_result_ms: int | None = None
    passages = 0
    ending = "cancelled"
    try:
        async for event in claims.stream(query.id):
            if isinstance(event, PassageClassified):
                passages += 1
                if first_result_ms is None:
                    first_result_ms = round((time.perf_counter() - started) * 1000)
            elif isinstance(event, ClaimDone | ClaimFailed):
                ending = "done" if isinstance(event, ClaimDone) else event.code
            yield _sent(_declared(event))
    except Exception:
        # Anything unplanned ends the stream on an event the client can read, never with its
        # text; a cancelled or closed stream is not an Exception and passes through.
        logger.exception("claim_stream_failed", hypothesis_hash=query.hypothesis_hash)
        ending = "internal"
        yield _sent(ClaimStreamEvent(ErrorEvent(event="error", data=ErrorOut(code="internal"))))
    finally:
        # The latency of the search (roadmap S11): never the hypothesis nor any text.
        logger.info(
            "claim_streamed",
            hypothesis_hash=query.hypothesis_hash,
            method_version=query.method.digest,
            passages=passages,
            ending=ending,
            first_result_ms=first_result_ms,
            total_ms=round((time.perf_counter() - started) * 1000),
        )


@router.get(
    "/{query_id}",
    responses={
        HTTPStatus.OK: {"headers": _METHOD_VERSION},
        **problem_responses(
            HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.SERVICE_UNAVAILABLE
        ),
    },
)
async def get_claim(
    query_id: UUID,
    response: Response,
    claims: Annotated[SearchClaim, Depends(get_search_claim)],
) -> ClaimOut:
    """The stored result of a search, under the method it was made with: what a share link
    shows. Nothing is classified; a passage not judged yet is ``pending``."""
    try:
        result = await claims.result(ClaimQueryId(query_id))
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail="No such search.") from None
    query = result.query
    response.headers["X-Method-Version"] = query.method.digest
    return ClaimOut(
        query_id=query.id,
        person_id=query.person_id,
        hypothesis=query.hypothesis_norm,
        filters=filters_as_dict(query.filters),
        created_at=query.created_at,
        passages=[_passage(item) for item in result.items],
        conclusion=_conclusion(result.conclusion),
        summary=None if result.summary is None else _summary(result.summary, None, cached=True),
        stats=_stats(result.stats),
        method=query.method.as_dict(),
        method_version=query.method.digest,
    )
