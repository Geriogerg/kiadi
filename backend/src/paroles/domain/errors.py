# SPDX-License-Identifier: AGPL-3.0-or-later
"""Domain exceptions. Adapters translate third-party errors into these."""

from enum import Enum


class DomainError(Exception):
    """Base class of every error raised by the domain."""


class InvariantViolationError(DomainError):
    """An entity was built with data that breaks one of its invariants."""


class InvalidTransition(DomainError):  # noqa: N818 (name used throughout the docs)
    """An event was applied to a status that does not accept it."""

    def __init__(self, status: Enum, event: Enum) -> None:
        super().__init__(f"event {event.value!r} is not allowed in status {status.value!r}")
        self.status = status
        self.event = event


class ChangeContextError(DomainError):
    """A versioned entity was written without saying who changes it or why."""


class NotFoundError(DomainError):
    """The entity to change does not exist."""


class ConflictError(DomainError):
    """The write contradicts what is already stored (duplicate key, broken reference)."""
