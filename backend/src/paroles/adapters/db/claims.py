# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored claim searches, the openings of their streams and their summaries (roadmap S11,
migrations 0015 and 0016)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from paroles.adapters.db.models import ClaimQueryRow, ClaimStreamOpeningRow, ClaimSummaryRow
from paroles.domain.claims import (
    ClaimQuery,
    LlmSystem,
    MethodVersion,
    filters_as_dict,
    filters_from_dict,
)
from paroles.domain.ids import ClaimQueryId, PassageId, PersonId
from paroles.domain.summary import StoredSummary, Summary, SummarySentence


def _query(row: ClaimQueryRow) -> ClaimQuery:
    return ClaimQuery(
        id=ClaimQueryId(row.id),
        person_id=PersonId(row.person_id),
        hypothesis_raw=row.hypothesis_raw,
        hypothesis_norm=row.hypothesis_norm,
        hypothesis_hash=row.hypothesis_hash,
        filters=filters_from_dict(row.filters),
        passage_ids=tuple(PassageId(passage_id) for passage_id in row.passage_ids),
        method=MethodVersion.from_dict(row.method_version),
        client_fingerprint_hash=row.client_fingerprint_hash,
        created_at=row.created_at,
    )


class SqlClaimQueryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, query: ClaimQuery) -> None:
        self._session.add(
            ClaimQueryRow(
                id=query.id,
                person_id=query.person_id,
                hypothesis_raw=query.hypothesis_raw,
                hypothesis_norm=query.hypothesis_norm,
                hypothesis_hash=query.hypothesis_hash,
                method_version=query.method.as_dict(),
                filters=filters_as_dict(query.filters),
                passage_ids=list(query.passage_ids),
                client_fingerprint_hash=query.client_fingerprint_hash,
            )
        )
        await self._session.flush()

    async def get(self, query_id: ClaimQueryId) -> ClaimQuery | None:
        row = await self._session.get(ClaimQueryRow, query_id)
        return None if row is None else _query(row)

    async def lock_client(self, fingerprint: str) -> None:
        # A transaction-level advisory lock on the fingerprint's 64-bit hash: released at the
        # end of the transaction, whatever ends it.
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:fingerprint, 0))"),
            {"fingerprint": fingerprint},
        )

    async def recent(self, fingerprint: str, *, since: datetime) -> tuple[int, datetime | None]:
        searches = (
            await self._session.execute(
                select(func.count(), func.min(ClaimQueryRow.created_at)).where(
                    ClaimQueryRow.client_fingerprint_hash == fingerprint,
                    ClaimQueryRow.created_at >= since,
                )
            )
        ).one()
        opening, earlier = ClaimStreamOpeningRow, aliased(ClaimStreamOpeningRow)
        # The first opening of a search (the smallest id, time-ordered) is part of it.
        again = exists().where(
            earlier.claim_query_id == opening.claim_query_id, earlier.id < opening.id
        )
        reopenings = (
            await self._session.execute(
                select(func.count(), func.min(opening.created_at)).where(
                    opening.client_fingerprint_hash == fingerprint,
                    opening.created_at >= since,
                    again,
                )
            )
        ).one()
        oldest = [moment for moment in (searches[1], reopenings[1]) if moment is not None]
        return int(searches[0]) + int(reopenings[0]), min(oldest, default=None)

    async def add_opening(self, query_id: ClaimQueryId, fingerprint: str) -> None:
        self._session.add(
            ClaimStreamOpeningRow(claim_query_id=query_id, client_fingerprint_hash=fingerprint)
        )
        await self._session.flush()

    async def opened(self, query_id: ClaimQueryId) -> bool:
        found = await self._session.scalar(
            select(exists().where(ClaimStreamOpeningRow.claim_query_id == query_id))
        )
        return bool(found)


def _sentences(summary: Summary) -> list[dict[str, Any]]:
    return [
        {"text": sentence.text, "passage_ids": [str(item) for item in sentence.passage_ids]}
        for sentence in summary.sentences
    ]


def _stored(row: ClaimSummaryRow) -> StoredSummary:
    return StoredSummary(
        summary=Summary(
            tuple(
                SummarySentence(
                    text=item["text"],
                    passage_ids=tuple(PassageId(UUID(item_id)) for item_id in item["passage_ids"]),
                )
                for item in row.sentences
            )
        ),
        passage_ids=tuple(PassageId(passage_id) for passage_id in row.passage_ids),
        system=LlmSystem(row.engine, row.engine_version, row.prompt_version),
        key=row.summary_key,
    )


class SqlClaimSummaryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, query_id: ClaimQueryId) -> StoredSummary | None:
        row = await self._session.scalar(
            select(ClaimSummaryRow).where(ClaimSummaryRow.claim_query_id == query_id)
        )
        return None if row is None else _stored(row)

    async def find(self, key: str) -> StoredSummary | None:
        row = await self._session.scalar(
            select(ClaimSummaryRow).where(ClaimSummaryRow.summary_key == key).limit(1)
        )
        return None if row is None else _stored(row)

    async def add(self, query_id: ClaimQueryId, stored: StoredSummary) -> None:
        system = stored.system
        await self._session.execute(
            insert(ClaimSummaryRow)
            .values(
                claim_query_id=query_id,
                sentences=_sentences(stored.summary),
                passage_ids=list(stored.passage_ids),
                engine=system.engine,
                engine_version=system.engine_version,
                prompt_version=system.prompt_version,
                summary_key=stored.key,
            )
            .on_conflict_do_nothing(index_elements=["claim_query_id"])
        )
