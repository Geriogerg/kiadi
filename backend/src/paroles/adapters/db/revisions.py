# SPDX-License-Identifier: AGPL-3.0-or-later
"""Version history: one full snapshot per write to a versioned entity."""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db.models import RevisionRow
from paroles.domain.ids import UserId
from paroles.domain.revisions import Revision
from paroles.ports.repositories import ChangeContext


def _to_json(value: object) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        # A value object nested in an entity (an affiliation of a person).
        value = {field.name: getattr(value, field.name) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _to_json(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_to_json(item) for item in value]
    if value is None or isinstance(value, str | int | float | bool):
        return value
    # A new field type must be handled explicitly rather than stored in an unknown form.
    raise TypeError(f"cannot snapshot a value of type {type(value).__name__}")


def snapshot(entity: object) -> dict[str, Any]:
    """Return every field of a domain entity as JSON-compatible data."""
    if not is_dataclass(entity) or isinstance(entity, type):
        raise TypeError(f"cannot snapshot {type(entity).__name__}")
    data: dict[str, Any] = _to_json(entity)
    return data


async def next_revision_number(session: AsyncSession, entity_type: str, entity_id: UUID) -> int:
    latest = await session.scalar(
        select(func.max(RevisionRow.revision)).where(
            RevisionRow.entity_type == entity_type, RevisionRow.entity_id == entity_id
        )
    )
    return (latest or 0) + 1


def record_revision(
    session: AsyncSession,
    *,
    entity_type: str,
    entity_id: UUID,
    number: int,
    data: dict[str, Any],
    context: ChangeContext,
) -> None:
    """Queue the revision in the caller's transaction: it is kept or lost with the change."""
    session.add(
        RevisionRow(
            entity_type=entity_type,
            entity_id=entity_id,
            revision=number,
            data=data,
            author_id=context.author_id,
            contribution_id=context.contribution_id,
            reason=context.reason,
        )
    )


async def list_revisions(
    session: AsyncSession, entity_type: str, entity_id: UUID
) -> list[Revision]:
    """Every revision of the entity, oldest first (read along the primary key)."""
    rows = await session.scalars(
        select(RevisionRow)
        .where(RevisionRow.entity_type == entity_type, RevisionRow.entity_id == entity_id)
        .order_by(RevisionRow.revision)
    )
    return [
        Revision(
            number=row.revision,
            data=row.data,
            author_id=UserId(row.author_id),
            reason=row.reason,
            created_at=row.created_at,
        )
        for row in rows
    ]
