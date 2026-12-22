# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices of content to review, and the decisions taken on them (roadmap S15,
docs/08-legal-checklist.md).

A reader names a statement or a passage, a category and an explanation. What a reader writes
(explanation, name, e-mail address) is personal data: an error names the rule that refused it,
never the value.

A moderator hides, restores or removes a statement, always with the facts and the ground of the
decision: they are kept with it, and never public.

The person a statement is attributed to, or someone who acts for them, may ask for a right of
reply: a text shown next to the statement once a moderator checked who asks. What is sent is
personal data too, until the reply is published.
"""

import base64
import binascii
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Self
from uuid import UUID

from paroles.domain.enums import (
    Attestation,
    DecisionTarget,
    ModerationActionKind,
    ReplyCapacity,
    ReplyStatus,
    ReportCategory,
    ReportStatus,
    ReportTargetType,
    Visibility,
)
from paroles.domain.errors import InvalidCursorError, InvalidTransition, InvariantViolationError
from paroles.domain.hypothesis import has_hidden_characters
from paroles.domain.ids import (
    ModerationActionId,
    PersonId,
    ReplyId,
    ReportId,
    StatementId,
    UserId,
)

# The explanation of a notice, in characters once trimmed: enough to say what is wrong.
EXPLANATION_MIN_CHARS = 20
EXPLANATION_MAX_CHARS = 5000
# Controls and line or paragraph separators (Unicode categories): see has_console_controls.
_CONSOLE_CONTROLS = frozenset({"Cc", "Zl", "Zp"})
NAME_MAX_CHARS = 200
EMAIL_MAX_CHARS = 254
# The facts and the ground of a decision, the means of a check of identity and the reason of a
# refused reply, each, in characters.
REASON_MAX_CHARS = 5000
# A moderator's decision on a contribution may be appealed for 6 months (S25, ⚠️ lawyer): the
# copy its decision rests on stays as long.
APPEAL_WINDOW_MONTHS = 6
# The most characters a server may allow in a reply (``reply_max_chars``, a setting).
REPLY_MAX_CHARS_LIMIT = 20_000
_DOMAIN_MIN_LABELS = 2  # "example.org": a dot inside the domain
# Besides letters and digits, what the part before the "@" may hold. None of the characters
# that give a mail header its structure (, ; : < > ( ) [ ] \ "): an address that held one
# would be read as a list, a group or a named mailbox, and its message would leave for
# recipients other than the address stored.
_LOCAL_PUNCTUATION = frozenset("!#$%&'*+-/=?^_`{|}~.")
_ENCODED_WORD = "=?"  # "=?utf-8?q?...?=": a header decodes it into another address
# A notice of illegal content names who sends it (docs/08-legal-checklist.md); the other
# categories may stay anonymous.
IDENTITY_REQUIRED = frozenset(
    {
        ReportCategory.DEFAMATION,
        ReportCategory.PRIVACY,
        ReportCategory.PRIVATE_PERSON,
        ReportCategory.COPYRIGHT,
        ReportCategory.FAKE_OR_DEEPFAKE,
        ReportCategory.OTHER_ILLEGAL,
    }
)
# Examined first (docs/08-legal-checklist.md items 4, 20 and 21): a wrong attribution or a
# cut that changes the meaning, a private person, fabricated content.
PRIORITY_CATEGORIES = frozenset(
    {
        ReportCategory.WRONG_ATTRIBUTION,
        ReportCategory.OUT_OF_CONTEXT,
        ReportCategory.PRIVATE_PERSON,
        ReportCategory.FAKE_OR_DEEPFAKE,
    }
)


@dataclass(frozen=True, slots=True)
class Notice:
    """A notice as stored: cleaned, with the identity its category needs."""

    category: ReportCategory
    explanation: str
    reporter_name: str | None
    reporter_email: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Report:
    """A notice as recorded, about a statement or one of its passages.

    Built from a cleaned ``Notice``: the good-faith declaration was made. The address of the
    sender is held encrypted only; ``client_fingerprint_hash`` is a keyed hash of the network
    address, all that is kept of it.

    ``target_type`` and ``target_id`` are what the reader named; ``statement_id`` is the
    statement it belonged to when the notice was received. A passage is replaced when its
    source corrects its words: the statement stays.
    """

    id: ReportId
    target_type: ReportTargetType
    target_id: UUID
    statement_id: StatementId | None = None
    category: ReportCategory
    explanation: str
    reporter_name: str | None = None
    reporter_email_encrypted: bytes | None = None
    status: ReportStatus = ReportStatus.RECEIVED
    client_fingerprint_hash: str | None = None
    created_at: datetime | None = None  # set by the database
    acknowledged_at: datetime | None = None
    decided_at: datetime | None = None
    # The decision that closed it, and when its notifier was told of it (S25c).
    decision_id: ModerationActionId | None = None
    decision_sent_at: datetime | None = None


def clean_notice(
    *,
    category: ReportCategory,
    explanation: str,
    reporter_name: str | None,
    reporter_email: str | None,
    good_faith: bool,
) -> Notice:
    """The notice as stored.

    Raises:
        InvariantViolationError: If a rule is broken. The message never holds what was sent.
    """
    if not good_faith:
        raise InvariantViolationError("A notice needs the declaration of good faith.")
    name, email = clean_name(reporter_name), clean_email(reporter_email)
    if category in IDENTITY_REQUIRED and (name is None or email is None):
        raise InvariantViolationError(
            "A notice of illegal content needs a name and an e-mail address."
        )
    return Notice(
        category=category,
        explanation=_explanation(explanation),
        reporter_name=name,
        reporter_email=email,
    )


def clean_name(name: str | None) -> str | None:
    """The name as stored: on one line, each run of blanks made one space, ``None`` when
    nothing is left. A moderator reads it on one line of a console: a line break kept in it
    would let who sends it write lines of their own there.

    Raises:
        InvariantViolationError: If it is too long or holds a character nobody sees.
    """
    if name is None:
        return None
    if has_hidden_characters(name):
        raise InvariantViolationError("The name holds invisible or unassigned characters.")
    trimmed = " ".join(name.split())
    if len(trimmed) > NAME_MAX_CHARS:
        raise InvariantViolationError(f"The name must hold at most {NAME_MAX_CHARS} characters.")
    return trimmed or None


def clean_email(email: str | None) -> str | None:
    """The e-mail address as stored: trimmed, ``None`` when nothing is left.

    Only its shape is checked: one ``@`` after something, no space, a dot inside the domain,
    and nothing a mail header would read as more than this one address.

    Raises:
        InvariantViolationError: If it is not an address. The message never holds it.
    """
    if email is None:
        return None
    trimmed = email.strip()
    if not trimmed:
        return None
    local, at, domain = trimmed.partition("@")
    labels = domain.split(".")
    well_formed = (
        len(trimmed) <= EMAIL_MAX_CHARS
        and not has_hidden_characters(trimmed)
        and not any(char.isspace() for char in trimmed)
        and bool(local and at)
        and "@" not in domain
        and len(labels) >= _DOMAIN_MIN_LABELS
        and all(labels)
        and all(char.isalnum() or char in _LOCAL_PUNCTUATION for char in local)
        and _ENCODED_WORD not in local
        and all(char.isalnum() or char == "-" for label in labels for char in label)
    )
    if not well_formed:
        raise InvariantViolationError("The e-mail address is not valid.")
    return trimmed


def unix_line_breaks(text: str) -> str:
    """The line breaks of any system as line feeds. A moderator reads the text on a console,
    where a carriage return kept in it would overwrite the start of a line."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def has_console_controls(text: str) -> bool:
    """Whether ``text`` holds a control or a line separator other than a line break and a
    tab: nothing a reader sees, and a console may act on it."""
    return any(
        char not in "\n\t" and unicodedata.category(char) in _CONSOLE_CONTROLS for char in text
    )


def _explanation(explanation: str) -> str:
    explanation = unix_line_breaks(explanation)
    if has_hidden_characters(explanation) or has_console_controls(explanation):
        raise InvariantViolationError("The explanation holds invisible or unassigned characters.")
    trimmed = explanation.strip()
    if not EXPLANATION_MIN_CHARS <= len(trimmed) <= EXPLANATION_MAX_CHARS:
        raise InvariantViolationError(
            f"The explanation must hold between {EXPLANATION_MIN_CHARS} and "
            f"{EXPLANATION_MAX_CHARS} characters."
        )
    return trimmed


@dataclass(frozen=True, slots=True)
class ReplyRequest:
    """A request for a right of reply as stored: cleaned, with who asks."""

    requester_name: str
    requester_capacity: ReplyCapacity
    requester_email: str
    text: str


@dataclass(frozen=True, slots=True)
class IdentityCheck:
    """How a moderator made sure of who asks for a right of reply, who checked and when. The
    means are the words of the moderator: kept with the request, never public."""

    means: str
    verified_by: UserId
    verified_at: datetime


def clean_means(means: str) -> str:
    """How who asks was checked, as stored: trimmed.

    Raises:
        InvariantViolationError: If it is blank or too long. The message never holds it.
    """
    trimmed = means.strip()
    if not trimmed:
        raise InvariantViolationError("Verifying who asks needs the means of the check.")
    if len(trimmed) > REASON_MAX_CHARS:
        raise InvariantViolationError(
            f"The means of a check must hold at most {REASON_MAX_CHARS} characters."
        )
    return trimmed


@dataclass(frozen=True, slots=True, kw_only=True)
class Reply:
    """A request for a right of reply as recorded, and what became of it.

    Built from a cleaned ``ReplyRequest``, for the person the statement is attributed to. The
    address of who asks is held encrypted only; ``client_fingerprint_hash`` is a keyed hash of
    the network address, all that is kept of it. Nothing of it is public until a moderator
    checked who asks (``identity_check``) and published the text.
    """

    id: ReplyId
    statement_id: StatementId
    person_id: PersonId
    # None once the purge erased who sent a reply published more than 3 years ago.
    requester_name: str | None
    requester_capacity: ReplyCapacity
    requester_email_encrypted: bytes | None = None
    text: str
    status: ReplyStatus = ReplyStatus.RECEIVED
    identity_check: IdentityCheck | None = None
    client_fingerprint_hash: str | None = None
    received_at: datetime | None = None  # set by the database
    published_at: datetime | None = None
    refusal_reason: str | None = None
    decided_at: datetime | None = None  # when it was published or refused


@dataclass(frozen=True, slots=True)
class PublishedReply:
    """A reply as a reader sees it next to its statement: its text, in which capacity it was
    sent and when it was published. Neither the name nor the address of who asked."""

    text: str
    capacity: ReplyCapacity
    published_at: datetime


def clean_reply_request(
    *,
    requester_name: str | None,
    requester_capacity: ReplyCapacity,
    requester_email: str | None,
    text: str,
    max_chars: int,
) -> ReplyRequest:
    """The request as stored. ``max_chars`` is the longest text a reply may hold, once
    trimmed: the caller's bound (a setting).

    Raises:
        InvariantViolationError: If a rule is broken. The message never holds what was sent.
    """
    name, email = clean_name(requester_name), clean_email(requester_email)
    if name is None:
        raise InvariantViolationError("A request for a right of reply needs the name of who asks.")
    if email is None:
        raise InvariantViolationError("A request for a right of reply needs an e-mail address.")
    if not isinstance(requester_capacity, ReplyCapacity):
        raise InvariantViolationError(
            "A request for a right of reply needs the capacity of who asks: "
            + " or ".join(capacity.value for capacity in ReplyCapacity)
            + "."
        )
    return ReplyRequest(
        requester_name=name,
        requester_capacity=requester_capacity,
        requester_email=email,
        text=_reply_text(text, max_chars),
    )


def _reply_text(text: str, max_chars: int) -> str:
    text = unix_line_breaks(text)
    if not text.strip():
        raise InvariantViolationError("A request for a right of reply needs its text.")
    if has_hidden_characters(text) or has_console_controls(text):
        raise InvariantViolationError(
            "The text of a reply holds invisible or unassigned characters."
        )
    trimmed = text.strip()
    if len(trimmed) > max_chars:
        raise InvariantViolationError(
            f"The text of a reply must hold at most {max_chars} characters."
        )
    return trimmed


class ReplyEvent(StrEnum):
    """What happens to a request for a right of reply: a moderator checked who asks, published
    the reply, or refused it."""

    VERIFY = "verify"
    PUBLISH = "publish"
    REFUSE = "refuse"


# A reply is published only once who asks was checked; published or refused, it never moves.
REPLY_OPEN_STATUSES = (ReplyStatus.RECEIVED, ReplyStatus.VERIFIED)
REPLY_TRANSITIONS: Mapping[tuple[ReplyStatus, ReplyEvent], ReplyStatus] = MappingProxyType(
    {
        (ReplyStatus.RECEIVED, ReplyEvent.VERIFY): ReplyStatus.VERIFIED,
        (ReplyStatus.VERIFIED, ReplyEvent.PUBLISH): ReplyStatus.PUBLISHED,
        **{(status, ReplyEvent.REFUSE): ReplyStatus.REFUSED for status in REPLY_OPEN_STATUSES},
    }
)


# A reply is owed quickly once it is asked for: a request still open this long after it was
# received is flagged in the queue of the moderators ("J+2").
REPLY_LATE_AFTER = timedelta(days=2)


def reply_is_late(reply: Reply, *, now: datetime) -> bool:
    """Whether an open request waits for more than two days, checked or not: it is still not
    answered. A published or refused one waits for nothing."""
    return (
        reply.status in REPLY_OPEN_STATUSES
        and reply.received_at is not None
        and now - reply.received_at > REPLY_LATE_AFTER
    )


def reply_transition(status: ReplyStatus, event: ReplyEvent) -> ReplyStatus:
    """The status a request for a right of reply reaches when ``event`` happens to it in
    ``status``.

    Raises:
        InvalidTransition: If the lifecycle has no such step (publishing needs ``verified``).
    """
    try:
        return REPLY_TRANSITIONS[(status, event)]
    except KeyError:
        raise InvalidTransition(status, event) from None


def clean_refusal_reason(reason: str) -> str:
    """Why a reply is refused, as stored: trimmed.

    Raises:
        InvariantViolationError: If it is blank or too long. The message never holds it.
    """
    trimmed = reason.strip()
    if not trimmed:
        raise InvariantViolationError("Refusing a reply needs a reason.")
    if len(trimmed) > REASON_MAX_CHARS:
        raise InvariantViolationError(
            f"The reason of a refusal must hold at most {REASON_MAX_CHARS} characters."
        )
    return trimmed


class ReportMeasure(StrEnum):
    """What a moderator does about the statement a report names, from the desk (S25c): a
    hide, or a legal removal. Either closes every open report about the statement."""

    HIDE = ModerationActionKind.HIDE.value
    REMOVE_LEGAL = ModerationActionKind.REMOVE_LEGAL.value


class ReportEvent(StrEnum):
    """What happens to a report: its acknowledgment left, a moderator opened it, a decision
    acted on its content, or it was rejected."""

    ACKNOWLEDGE = "acknowledge"
    REVIEW = "review"
    ACTION = "action"
    REJECT = "reject"


# A report is open until a decision closes it (actioned, rejected); then it never moves.
OPEN_STATUSES = (ReportStatus.RECEIVED, ReportStatus.ACKNOWLEDGED, ReportStatus.IN_REVIEW)
REPORT_TRANSITIONS: Mapping[tuple[ReportStatus, ReportEvent], ReportStatus] = MappingProxyType(
    {
        (ReportStatus.RECEIVED, ReportEvent.ACKNOWLEDGE): ReportStatus.ACKNOWLEDGED,
        (ReportStatus.RECEIVED, ReportEvent.REVIEW): ReportStatus.IN_REVIEW,
        (ReportStatus.ACKNOWLEDGED, ReportEvent.REVIEW): ReportStatus.IN_REVIEW,
        **{(status, ReportEvent.ACTION): ReportStatus.ACTIONED for status in OPEN_STATUSES},
        **{(status, ReportEvent.REJECT): ReportStatus.REJECTED for status in OPEN_STATUSES},
    }
)


def report_transition(status: ReportStatus, event: ReportEvent) -> ReportStatus:
    """The status a report reaches when ``event`` happens to it in ``status``.

    Raises:
        InvalidTransition: If the lifecycle has no such step (a closed report is final).
    """
    try:
        return REPORT_TRANSITIONS[(status, event)]
    except KeyError:
        raise InvalidTransition(status, event) from None


# What each action does to the visibility of a statement. Nothing else is allowed: a legal
# removal is never restored, content that was never published is not moderated, and
# ``relabel`` and ``correct_attribution`` are not available yet.
VISIBILITY_AFTER: Mapping[tuple[ModerationActionKind, Visibility], Visibility] = MappingProxyType(
    {
        (ModerationActionKind.HIDE, Visibility.PUBLIC): Visibility.HIDDEN_MODERATED,
        (ModerationActionKind.RESTORE, Visibility.HIDDEN_MODERATED): Visibility.PUBLIC,
        (ModerationActionKind.REMOVE_LEGAL, Visibility.PUBLIC): Visibility.REMOVED_LEGAL,
        (ModerationActionKind.REMOVE_LEGAL, Visibility.HIDDEN_MODERATED): Visibility.REMOVED_LEGAL,
    }
)

# Why the history of a statement says it changed. PUBLIC, shown by the history page: fixed
# texts only. The facts and the ground of the decision live in ``moderation_action``.
PUBLIC_REASONS: Mapping[ModerationActionKind, str] = MappingProxyType(
    {
        ModerationActionKind.HIDE: "moderation: hidden pending review",
        ModerationActionKind.RESTORE: "moderation: restored",
        ModerationActionKind.REMOVE_LEGAL: "moderation: removed for a legal reason",
    }
)


def visibility_after(action: ModerationActionKind, current: Visibility) -> Visibility:
    """The visibility of a statement once ``action`` is taken on it.

    Raises:
        InvalidTransition: If the action cannot be taken on a statement that is ``current``.
    """
    try:
        return VISIBILITY_AFTER[(action, current)]
    except KeyError:
        raise InvalidTransition(current, action) from None


DECISIONS_ON: Mapping[DecisionTarget, frozenset[ModerationActionKind]] = MappingProxyType(
    {
        DecisionTarget.STATEMENT: frozenset(
            {
                ModerationActionKind.HIDE,
                ModerationActionKind.RESTORE,
                ModerationActionKind.REMOVE_LEGAL,
                ModerationActionKind.UPHOLD,
            }
        ),
        # A batch (S37) is also withdrawn whole (a hide), and its withdrawal restored or kept
        # when its importer appeals it.
        DecisionTarget.CONTRIBUTION: frozenset(
            {
                ModerationActionKind.APPROVE,
                ModerationActionKind.REJECT,
                ModerationActionKind.HIDE,
                ModerationActionKind.RESTORE,
                ModerationActionKind.UPHOLD,
            }
        ),
        DecisionTarget.REPORT: frozenset({ModerationActionKind.REJECT_REPORT}),
    }
)
"""The decisions a moderator may take on each kind of target."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ModerationAction:
    """A decision about a statement, a contribution or a report, with its reasons: what was
    found (the facts and circumstances) and the rule or the law it rests on (the ground). A
    person takes it and is named; no decision is automated.

    The reasons are kept with the decision and never public: the history of the statement
    tells only that it was moderated. ``sent_to_author`` says the facts were written to be sent
    to the author of the content (S25): a contribution's contributor, who reads the facts and
    the ground. ``attestations`` are what the moderator states they checked when approving a
    contribution.
    """

    id: ModerationActionId
    target_type: DecisionTarget
    target_id: UUID
    action: ModerationActionKind
    facts_and_circumstances: str
    legal_or_policy_ground: str
    decided_by: UserId
    report_id: ReportId | None = None
    sent_to_author: bool = False
    attestations: frozenset[Attestation] = frozenset()
    automated: bool = False
    created_at: datetime | None = None  # set by the database
    notified_at: datetime | None = None  # when its author was told (S25)

    def __post_init__(self) -> None:
        _check_reason("facts_and_circumstances", self.facts_and_circumstances)
        _check_reason("legal_or_policy_ground", self.legal_or_policy_ground)
        if self.automated:
            raise InvariantViolationError("No moderation action is automated: a person decides.")
        if self.action not in DECISIONS_ON[self.target_type]:
            raise InvariantViolationError(
                f"A decision on a {self.target_type.value} cannot be {self.action.value}."
            )
        if self.attestations and self.action is not ModerationActionKind.APPROVE:
            raise InvariantViolationError("Only an approval carries what its moderator attests.")
        if self.report_id is not None and self.target_type is DecisionTarget.CONTRIBUTION:
            raise InvariantViolationError("A decision on a contribution answers no report.")


# A notifier's name shorter than this is a word like the others: "Al" is in "légal".
_NOTIFIER_NAME_MIN_CHARS = 3


def names_a_notifier(
    reasons: Iterable[str], *, names: Iterable[str | None], addresses: Iterable[str]
) -> bool:
    """Whether one of the reasons holds the name of a notifier (as stored, of three characters
    or more) as whole words, whatever the case and the accents, or their address (S25c): the
    facts go to the contributor and the ground to the notifiers, so neither may say who
    reported. "Ali" is no part of "alinéa"."""
    looked_for = [
        _words(name)
        for name in names
        if name is not None and len(name.strip()) >= _NOTIFIER_NAME_MIN_CHARS
    ]
    folded = [reason.casefold() for reason in reasons]
    said = [_words(reason) for reason in folded]
    if any(_holds(words, name) for name in looked_for if name for words in said):
        return True
    wanted = [address.strip().casefold() for address in addresses if address.strip()]
    return any(address in reason for address in wanted for reason in folded)


def _words(text: str) -> list[str]:
    """The words of ``text``, case and accents aside."""
    bare = unicodedata.normalize("NFKD", text.casefold())
    return re.findall(r"\w+", "".join(c for c in bare if not unicodedata.combining(c)))


def _holds(words: list[str], name: list[str]) -> bool:
    """Whether ``name`` is in ``words``, its words one after the other."""
    return any(words[i : i + len(name)] == name for i in range(len(words) - len(name) + 1))


def clean_reasons(facts: str, ground: str) -> tuple[str, str]:
    """The facts and the ground of a decision as stored: trimmed.

    Raises:
        InvariantViolationError: If one is blank or too long. The message never holds it.
    """
    facts, ground = facts.strip(), ground.strip()
    _check_reason("facts_and_circumstances", facts)
    _check_reason("legal_or_policy_ground", ground)
    return facts, ground


def _check_reason(name: str, reason: str) -> None:
    if not reason.strip():
        raise InvariantViolationError(f"A moderation decision needs its {name}.")
    if len(reason) > REASON_MAX_CHARS:
        raise InvariantViolationError(
            f"The {name} of a moderation decision must hold at most {REASON_MAX_CHARS} characters."
        )


_CURSOR_MAX_CHARS = 200
_NOT_A_CURSOR = "the cursor is not one of this server"


@dataclass(frozen=True, slots=True)
class DeskCounts:
    """What waits in each section of the moderators' desk (S25c): counts only, never a word,
    a name nor an address. ``priority_reports`` are among ``open_reports``; the held items of
    the maintainer's imports (S35) and the requests for a right of reply (command line) are
    decided elsewhere."""

    held: int
    persons: int
    statement_appeals: int
    open_reports: int
    priority_reports: int
    unreviewed_feedback: int
    held_imports: int
    waiting_replies: int
    batches: int = 0  # the batches of entries that wait for a decision (S37)


@dataclass(frozen=True, slots=True)
class DeskCursor:
    """Where a page of a moderators' desk ended (S25c): the next one starts just after this
    item. Items come by ``rank`` (a report's priority first), then oldest first."""

    rank: int
    created_at: datetime
    id: UUID

    def encode(self) -> str:
        """An opaque token, safe in a URL."""
        payload = {"r": self.rank, "t": self.created_at.isoformat(), "i": str(self.id)}
        raw = json.dumps(payload, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, value: str) -> Self:
        """The cursor that ``encode`` wrote.

        Raises:
            InvalidCursorError: For anything else. The message never holds the value.
        """
        if not value or len(value) > _CURSOR_MAX_CHARS:
            raise InvalidCursorError(_NOT_A_CURSOR)
        try:
            raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
            payload = json.loads(raw)
            rank, created_at = payload["r"], datetime.fromisoformat(payload["t"])
            item = UUID(payload["i"])
        except (binascii.Error, ValueError, KeyError, TypeError, AttributeError):
            raise InvalidCursorError(_NOT_A_CURSOR) from None
        if type(rank) is not int or created_at.tzinfo is None:
            raise InvalidCursorError(_NOT_A_CURSOR)
        return cls(rank, created_at, item)
