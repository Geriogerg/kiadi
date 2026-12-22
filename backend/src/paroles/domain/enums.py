# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controlled vocabularies of the data model (docs/03-architecture.md §3.4 and §3.7).

Values are stored as text with a CHECK constraint generated from these enums.
"""

from enum import StrEnum


class DataLayer(StrEnum):
    """Who brought the data in: the platform's bulk imports, or user contributions (ADR-0009)."""

    CURATED = "curated"
    COMMUNITY = "community"


class PersonKind(StrEnum):
    POLITICIAN = "politician"
    SCIENTIST = "scientist"
    INTELLECTUAL = "intellectual"
    OTHER = "other"


class PersonStatus(StrEnum):
    ACTIVE = "active"
    PROPOSED = "proposed"  # no Wikidata QID yet, waiting for review
    REJECTED = "rejected"


class DatePrecision(StrEnum):
    """How much of a stored date is known. What lies beyond it must never be shown."""

    DAY = "day"
    MONTH = "month"
    YEAR = "year"


class PublisherKind(StrEnum):
    OFFICIAL = "official"
    PARLIAMENT = "parliament"
    MEDIA = "media"
    PODCAST = "podcast"
    SOCIAL_PLATFORM = "social_platform"
    OTHER = "other"


class TrustTier(StrEnum):
    OFFICIAL = "official"
    IDENTIFIED_MEDIA = "identified_media"
    UNVERIFIED = "unverified"


class SourceKind(StrEnum):
    SPEECH_TEXT = "speech_text"
    PARLIAMENT_RECORD = "parliament_record"
    AUDIO = "audio"
    VIDEO = "video"
    PRESS_ARTICLE = "press_article"
    SOCIAL_POST = "social_post"


class OriginKind(StrEnum):
    BULK_IMPORT = "bulk_import"
    CONTRIBUTION = "contribution"


class ArchiveProvider(StrEnum):
    WAYBACK = "wayback"
    INTERNAL_SNAPSHOT = "internal_snapshot"


class ArchiveStatus(StrEnum):
    PENDING = "pending"
    OK = "ok"
    FAILED = "failed"
    EXPIRED = "expired"  # a private copy deleted past its retention; the row stays (ADR-0034, 9)


class SpeakerRole(StrEnum):
    SUBJECT = "subject"
    INTERVIEWER = "interviewer"
    OTHER_GUEST = "other_guest"
    UNKNOWN = "unknown"


class AttributionMethod(StrEnum):
    TEXT_CUES = "text_cues"
    VOICEPRINT = "voiceprint"
    METADATA = "metadata"
    MANUAL = "manual"


class AttributionStatus(StrEnum):
    PROPOSED = "proposed"
    VALIDATED = "validated"
    REJECTED = "rejected"


class VerificationLevel(StrEnum):
    """How a statement was checked against its source. Shown as a label, never as a verdict."""

    OFFICIAL = "official"
    AUTO_VERIFIED = "auto_verified"
    QUOTE_FOUND_UNRATED_SOURCE = "quote_found_unrated_source"
    UNVERIFIABLE = "unverifiable"
    HUMAN_VERIFIED = "human_verified"
    # In a batch a moderator accepted whole on the reading of a sample of its sources: these
    # words were not read one by one (S37, ADR-0037).
    SAMPLE_CHECKED = "sample_checked"
    PENDING = "pending"
    REJECTED = "rejected"


class Visibility(StrEnum):
    PUBLIC = "public"
    HIDDEN_PENDING = "hidden_pending"
    HIDDEN_MODERATED = "hidden_moderated"
    REMOVED_LEGAL = "removed_legal"


class StanceLabel(StrEnum):
    """Relation between one passage and the user's hypothesis; never a claim about the person."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    NUANCED = "nuanced"
    OFF_TOPIC = "off_topic"


class StanceFlag(StrEnum):
    REPORTED_SPEECH = "reported_speech"
    IRONY_SUSPECTED = "irony_suspected"
    CONDITIONAL = "conditional"
    QUESTION = "question"
    NEGATION_SCOPE = "negation_scope"


class LlmPurpose(StrEnum):
    """What a paid LLM call was for (``llm_usage``)."""

    STANCE = "stance"
    SUMMARY = "summary"
    TOPICS = "topics"


class PipelineStepStatus(StrEnum):
    """Where one step of a pipeline stands for one entity (``pipeline_step``), such as the checks
    of a contribution (S21, ADR-0034 point 1)."""

    RUNNING = "running"  # taken by a worker, until its lease ends
    FAILED = "failed"  # tried, to be tried again after a pause
    DONE = "done"


class LlmOutcome(StrEnum):
    """How a paid LLM call ended: a valid answer, answers refused by the checks, or no answer."""

    OK = "ok"
    INVALID_OUTPUT = "invalid_output"
    FAILED = "failed"


class ContributionKind(StrEnum):
    ADD_PERSON = "add_person"
    ADD_SOURCE = "add_source"
    ADD_STATEMENT = "add_statement"
    CORRECT_STATEMENT = "correct_statement"
    FIX_ATTRIBUTION = "fix_attribution"
    ADD_CONTEXT = "add_context"
    # Entries a person with the importer role uploaded in one file, decided whole (S37).
    IMPORT_BATCH = "import_batch"


class ContributionStatus(StrEnum):
    SUBMITTED = "submitted"
    AUTO_CHECKING = "auto_checking"
    AUTO_REJECTED = "auto_rejected"
    AWAITING_REVIEW = "awaiting_review"
    PUBLISHED = "published"
    REJECTED = "rejected"
    UNDER_DISPUTE = "under_dispute"
    HIDDEN_MODERATED = "hidden_moderated"
    WITHDRAWN = "withdrawn"


class CheckKind(StrEnum):
    SCHEMA_VALID = "schema_valid"
    URL_REACHABLE = "url_reachable"
    TEXT_MATCH = "text_match"
    ASR_MATCH = "asr_match"
    ARCHIVE_CREATED = "archive_created"
    DUPLICATE = "duplicate"
    PUBLISHER_ALLOWLIST = "publisher_allowlist"
    SPEAKER_IDENTITY = "speaker_identity"
    PUBLIC_FIGURE = "public_figure"  # fails for a private individual (ADR-0009: rejected)


class CheckResult(StrEnum):
    PASS = "pass"  # noqa: S105 (a check result, not a password)
    FAIL = "fail"
    NEEDS_REVIEW = "needs_review"
    ERROR = "error"


class UserKind(StrEnum):
    HUMAN = "human"
    BOT = "bot"
    ADMIN = "admin"


class LinkPurpose(StrEnum):
    """What a link sent by mail opens (S19): a new account, or a session of an account."""

    SIGN_UP = "sign_up"
    LOGIN = "login"


class ReportCategory(StrEnum):
    DEFAMATION = "defamation"
    WRONG_ATTRIBUTION = "wrong_attribution"
    OUT_OF_CONTEXT = "out_of_context"
    NOT_A_QUOTE = "not_a_quote"
    PRIVACY = "privacy"
    PRIVATE_PERSON = "private_person"
    FAKE_OR_DEEPFAKE = "fake_or_deepfake"
    COPYRIGHT = "copyright"
    OTHER_ILLEGAL = "other_illegal"
    OTHER = "other"


class ReportTargetType(StrEnum):
    """What a notice names: a whole statement, or one of its passages."""

    STATEMENT = "statement"
    PASSAGE = "passage"


class ReportStatus(StrEnum):
    RECEIVED = "received"
    ACKNOWLEDGED = "acknowledged"
    IN_REVIEW = "in_review"
    ACTIONED = "actioned"
    REJECTED = "rejected"


class ModerationActionKind(StrEnum):
    HIDE = "hide"
    RESTORE = "restore"
    REMOVE_LEGAL = "remove_legal"
    RELABEL = "relabel"
    CORRECT_ATTRIBUTION = "correct_attribution"
    APPROVE = "approve"  # a held contribution published, a proposed person accepted (S25)
    REJECT = "reject"  # a held contribution or a proposed person refused (S25)
    REJECT_REPORT = "reject_report"  # a notice closed without acting on the content (S25)
    UPHOLD = "uphold"  # an appealed decision kept (S25)


class DecisionTarget(StrEnum):
    """What a moderation decision is about: a statement (its passages follow it), a
    contribution (held, or a proposed person) or a notice it closes without acting."""

    STATEMENT = "statement"
    CONTRIBUTION = "contribution"
    REPORT = "report"


class Attestation(StrEnum):
    """What a moderator who approves states they checked themselves (S25)."""

    READ_AT_SOURCE = "read_at_source"  # the words, as published, read at the source
    PERSONS_WORDS = "persons_words"  # the words are the person's, not a journalist's or another's


class AppealStatus(StrEnum):
    """Where an appeal against a moderator's decision stands (S25c, ADR-0036)."""

    OPEN = "open"  # waiting for its answer, a later decision
    UPHELD = "upheld"  # the answer kept the decision
    REVERSED = "reversed"  # the answer undid it
    WITHDRAWN = "withdrawn"  # the account was deleted before the answer


class FeedbackOutcome(StrEnum):
    """What a moderator made of a reader's feedback on a stance label (S25c)."""

    KEPT = "kept"  # kept for the evaluation (docs/07-evaluation.md)
    DISMISSED = "dismissed"  # no follow-up: its comment is erased at once


class ReplyStatus(StrEnum):
    RECEIVED = "received"
    VERIFIED = "verified"
    PUBLISHED = "published"
    REFUSED = "refused"


class ReplyCapacity(StrEnum):
    """Who asks for a right of reply: the person the statement is attributed to, or someone
    who acts for them."""

    PERSON = "person"
    REPRESENTATIVE = "representative"
