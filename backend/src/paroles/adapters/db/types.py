# SPDX-License-Identifier: AGPL-3.0-or-later
"""Custom column types."""

from enum import StrEnum

from sqlalchemy import Dialect, Text
from sqlalchemy.types import TypeDecorator


class EnumText[E: StrEnum](TypeDecorator[E]):
    """A domain ``StrEnum`` stored as ``text``.

    The allowed values are enforced in the database by a CHECK constraint generated from the
    enum (see ``models.py``), not by a native PostgreSQL ENUM type: values of a native type
    cannot be removed, and the vocabulary is still evolving.
    """

    impl = Text
    cache_ok = True

    def __init__(self, enum_cls: type[E]) -> None:
        super().__init__()
        self.enum_cls = enum_cls

    def process_bind_param(self, value: E | str | None, dialect: Dialect) -> str | None:
        """Validate on the way in: an unknown value raises ``ValueError``."""
        return None if value is None else self.enum_cls(value).value

    def process_result_value(self, value: str | None, dialect: Dialect) -> E | None:
        return None if value is None else self.enum_cls(value)
