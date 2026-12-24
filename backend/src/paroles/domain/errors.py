# SPDX-License-Identifier: AGPL-3.0-or-later
"""Domain exceptions. Adapters translate third-party errors into these."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from paroles.domain.entry_format import EntryError


class DomainError(Exception):
    """Base class of every error raised by the domain."""


class InvariantViolationError(DomainError):
    """An entity was built with data that breaks one of its invariants."""


class ProposalRefusal(StrEnum):
    """Why a proposal is refused, in a fixed word (roadmap S24): the site says it in plain French
    next to the field it names. Never what was sent."""

    EMPTY = "empty"
    TOO_LONG = "too_long"
    HIDDEN_CHARACTER = "hidden_character"
    MALFORMED = "malformed"
    NOT_A_PAGE = "not_a_page"
    NOT_PUBLIC = "not_public"
    CREDENTIALS = "credentials"
    NOT_A_TWEET = "not_a_tweet"
    COPY_OF_X = "copy_of_x"
    TWEET_KIND = "tweet_kind"
    TWEET_DATE = "tweet_date"
    RECORDING_KIND = "recording_kind"
    MOMENT_NOT_ALLOWED = "moment_not_allowed"
    MOMENT_MISSING = "moment_missing"
    MOMENT_NEGATIVE = "moment_negative"
    MOMENT_BEYOND_A_DAY = "moment_beyond_a_day"
    MOMENT_REVERSED = "moment_reversed"
    UNKNOWN_PERSON = "unknown_person"


class ProposalRefusedError(InvariantViolationError):
    """A contribution breaks a rule (roadmap S20). ``field`` is where, in what the contributor
    sent; the message names the rule, never what was sent."""

    def __init__(self, field: tuple[str, ...], message: str, reason: ProposalRefusal) -> None:
        super().__init__(message)
        self.field = field
        self.reason = reason  # the rule in a fixed word, which the site says in plain French


class InvalidTransition(DomainError):  # noqa: N818 (name used throughout the docs)
    """An event was applied to a status that does not accept it."""

    def __init__(self, status: Enum, event: Enum) -> None:
        super().__init__(f"event {event.value!r} is not allowed in status {status.value!r}")
        self.status = status
        self.event = event


class ChangeContextError(DomainError):
    """A versioned entity was written without saying who changes it or why."""


class ConfigurationError(DomainError):
    """A setting is missing or wrong for what was asked. The message never holds a secret."""


class NotFoundError(DomainError):
    """The entity to change does not exist."""


class ConflictError(DomainError):
    """The write contradicts what is already stored (duplicate key, broken reference)."""


class BatchWithdrawnError(ConflictError):
    """A statement of a withdrawn batch is not restored alone: only the restore of its batch
    makes the batch public again (S37, ADR-0037). Carries the batch to restore first."""

    def __init__(self, message: str, *, batch_id: UUID) -> None:
        super().__init__(message)
        self.batch_id = batch_id


class MethodChangedError(ConflictError):
    """A search made with another method (models, prompts, settings) than the current one:
    classifying it again would mix two methods in one result. Its stored result stays."""


class HandleTakenError(ConflictError):
    """A sign-up chose the handle of another account (roadmap S19)."""


class StaleTermsError(ConflictError):
    """A sign-up accepted a version of the CGU that is no longer the current one (S19)."""


class OutdatedTermsError(ConflictError):
    """The account has not accepted the current CGU, which a contribution needs (S24)."""


class KnownPersonError(ConflictError):
    """A person is proposed whom the site already shows (S24): ``person_id`` is theirs."""

    def __init__(self, person_id: UUID) -> None:
        super().__init__("this person is on the site")
        self.person_id = person_id


class AssemblyReferenceTakenError(ConflictError):
    """An item's reference at the Assembly is already another person's (S25): one reference,
    one person. ``person_id``: theirs, when the site shows them."""

    def __init__(
        self, person_id: UUID | None, detail: str = "the Assembly reference is another person's"
    ) -> None:
        super().__init__(detail)
        self.person_id = person_id


class AccountGoneError(DomainError):
    """The account was deleted while a change of it waited: it is signed out (S20)."""


class NotAContributorError(DomainError):
    """An account that is not a person's (a moderator's) does not contribute (S25, ADR-0036)."""


class NotAnImporterError(DomainError):
    """Only a person's account with the importer's role uploads a file of entries (S37)."""


class BatchRefusedError(DomainError):
    """A file of entries uploaded on the site is refused as a whole (S37, ADR-0037):
    ``errors`` are what breaks the rules (``entry_format.EntryError``, line 0 for the whole
    file), each with its fixed code; ``truncated`` when more were found than are told."""

    def __init__(self, errors: Sequence["EntryError"], *, truncated: bool = False) -> None:
        super().__init__(f"{len(errors)} errors: the file is refused")
        self.errors = tuple(errors)
        self.truncated = truncated


class AttestationMissingError(InvariantViolationError):
    """An approval lacks what its moderator must attest for it (S25, ADR-0036)."""


class NotApprovableError(DomainError):
    """The checks run again on the copy refuse what an approval would publish (S25): ``code``
    is the fixed word of the refusal (``domain.review.ApprovalRefusal``)."""

    def __init__(self, code: str) -> None:
        super().__init__(f"the contribution cannot be approved: {code}")
        self.code = code


class PersonRefusal(StrEnum):
    """Why a proposed person cannot be accepted on a Wikidata item under a name (S25), in a
    fixed word: the site says it in plain French."""

    NOT_IN_WIKIDATA = "not_in_wikidata"  # Wikidata has no such item (deleted, merged)
    NOT_A_HUMAN = "not_a_human"  # the item is not an instance of human (P31 Q5)
    NOT_A_LABEL = "not_a_wikidata_label"  # the name is none of the item's labels


class PersonNotAcceptableError(DomainError):
    """A proposed person cannot be accepted on this Wikidata item under this name (S25):
    ``code`` says why."""

    def __init__(self, code: PersonRefusal) -> None:
        super().__init__(f"the person cannot be accepted: {code.value}")
        self.code = code


class AppealRefusal(StrEnum):
    """Why a decision cannot be appealed now (S25c), in a fixed word: the site says it in plain
    French."""

    NOT_APPEALABLE = "not_appealable"  # an approval, a restore, a legal removal, none at all
    TOO_LATE = "too_late"  # its last day to appeal is over
    ALREADY_APPEALED = "already_appealed"  # a decision is appealed once
    FINAL = "final"  # the answer to an appeal
    CHANGED = "changed"  # the page shows a decision that is no longer the one in force


class AppealRefusedError(ConflictError):
    """A decision cannot be appealed now (S25c): ``code`` says why. Nothing was written."""

    def __init__(self, code: AppealRefusal) -> None:
        super().__init__(f"the decision cannot be appealed: {code.value}")
        self.code = code


class ChangedSincePreviewError(ConflictError):
    """What a decision would write is no longer what its moderator read (S25): the words an
    approval would publish, or the Assembly reference an acceptance would keep."""


class CopyMissingError(DomainError):
    """The kept copy of a source is gone, or is not the one its row names (S25): no decision
    rests on it."""


class LinkUnusableError(DomainError):
    """A link sent by mail is unknown, used, expired, or names an account that is gone
    (roadmap S19). The message never holds the token."""


class InvalidCursorError(DomainError):
    """The cursor of a paged list is not one this server gave."""


class UnknownTopicError(DomainError):
    """A filter names a theme that the taxonomy does not hold."""


class RateLimitedError(DomainError):
    """The client made too many searches (or sent too many notices) in the window; it may try
    again in ``retry_after_s`` seconds."""

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(f"too many searches: retry in {retry_after_s} s")
        self.retry_after_s = retry_after_s


class FeedbackLimitError(DomainError):
    """A stance label already holds as much feedback as it may (roadmap S12)."""


class MailError(DomainError):
    """A message could not be handed to the mail server. The message of the error never holds
    the address it was for (roadmap S15)."""


class PiiCipherError(DomainError):
    """A stored personal value cannot be read: wrong key, or altered. The message holds neither
    the value nor what was stored (roadmap S15)."""


class ModerationRefusedError(DomainError):
    """A moderation command cannot run: the account that asks is not a moderator
    (roadmap S15)."""


@dataclass(frozen=True, slots=True)
class RegistryIssue:
    """One problem in a registry file: where it is and what is wrong."""

    file: str
    message: str
    entry: str | None = None
    field: str | None = None

    def __str__(self) -> str:
        return ": ".join(part for part in (self.file, self.entry, self.field, self.message) if part)


class RegistryError(DomainError):
    """A registry file is missing, unreadable or holds invalid entries."""

    def __init__(self, issues: Sequence[RegistryIssue]) -> None:
        super().__init__("\n".join(str(issue) for issue in issues))
        self.issues = tuple(issues)


class DirectoryError(DomainError):
    """An external directory of persons (Wikidata) could not be read."""


class ImportRefusedError(DomainError):
    """A bulk import cannot run: wrong account, or an entry the preflight should have refused."""


class VectorFileError(DomainError):
    """A file of texts to embed or of their vectors is malformed; the message names the line."""


class SourceReadError(DomainError):
    """A source file cannot be read safely: malformed, unsafe (XML entities) or incomplete."""


class ReasonsNameANotifierError(InvariantViolationError):
    """The facts or the ground of a decision name who reported the content, or give their
    address (S25c): the facts go to the contributor and the ground to the notifiers, so neither
    may say who reported. The message never holds the reasons nor the name."""

    def __init__(self) -> None:
        super().__init__("the reasons name who reported: write them without their name or address")
