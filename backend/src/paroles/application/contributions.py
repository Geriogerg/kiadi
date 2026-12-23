# SPDX-License-Identifier: AGPL-3.0-or-later
"""The contributions of an account (roadmap S20, ADR-0033).

A signed-in account proposes the words of a person with their source. The proposal is stored
as an entry of the format every statement enters by (``paroles.statement/1``), and waits in
``submitted`` for the checks of S21, which write it as an import is written. Nothing is
published here: no source, no statement, no passage.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime

from paroles.application.appeals import APPEAL_AUDIT_TARGET, standing
from paroles.application.intake import ClientLimit
from paroles.domain.accounts import TERMS_VERSION
from paroles.domain.appeal import Appeal, appealable, clean_explanation
from paroles.domain.contribution import ContributionCursor, ContributionEvent
from paroles.domain.contribution_entry import PAYLOAD_VERSION, StatementProposal, proposal_entry
from paroles.domain.contributor_tier import ContributorTier, TierRule, contributor_tier
from paroles.domain.entities import AppUser, Contribution, Person, VerificationCheck
from paroles.domain.entry_format import EntryV1, stored_entry
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DecisionTarget,
    ModerationActionKind,
    PersonStatus,
    UserKind,
)
from paroles.domain.errors import (
    AccountGoneError,
    AppealRefusal,
    AppealRefusedError,
    InvalidTransition,
    KnownPersonError,
    NotAContributorError,
    NotFoundError,
    OutdatedTermsError,
    ProposalRefusal,
    ProposalRefusedError,
)
from paroles.domain.ids import (
    AppealId,
    ContributionId,
    ModerationActionId,
    PersonId,
    StatementId,
    UserId,
    uuid7,
)
from paroles.domain.import_batch import BatchHeader
from paroles.domain.moderation import ModerationAction
from paroles.domain.person_proposal import (
    PERSON_PROPOSAL_VERSION,
    PersonProposal,
    checked_person_proposal,
)
from paroles.domain.public_checks import PublicCheck, public_checks
from paroles.domain.verification_queue import CONTRIBUTION_ENTITY, VERIFY_STEP
from paroles.ports.repositories import UnitOfWork


async def hold_contributor(uow: UnitOfWork, contributor: AppUser) -> AppUser:
    """Hold the account before a change of its contributions (the lock rule, ADR-0033): such
    changes are made one after the other, and after a deletion of it. The account as held.

    Raises:
        AccountGoneError: If it was deleted meanwhile, while the change waited for it.
    """
    account = await uow.users.hold(contributor.id)
    if account is None or account.deleted_at is not None:
        raise AccountGoneError("the account was deleted")
    return account


async def on_current_terms(uow: UnitOfWork, account: AppUser) -> None:
    """A contribution is made under the CGU of today (S24), which the account accepted.

    Raises:
        OutdatedTermsError: If it accepted only older ones.
    """
    if TERMS_VERSION not in {version for version, _ in await uow.terms.of_user(account.id)}:
        raise OutdatedTermsError("accept the CGU of today first")


# One answer for a person that does not exist and for one a reader cannot see.
NO_SUCH_PERSON = "choose a person of the site"
WITHDRAWN = "withdrawn by its contributor"  # the decision of a withdrawal
WITHDRAWN_BY_DELETION = "withdrawn: its account was deleted"


AUDIT_TARGET = "contribution"


async def audit_transition(
    uow: UnitOfWork, before: Contribution, after: Contribution, *, by: UserId | None
) -> None:
    """Record a change of status of a contribution (ADR-0034, 11): who, which one, from what to
    what; never what it proposes."""
    await uow.audit.record(
        f"contribution.{after.status.value}",
        actor_id=by,
        target_type=AUDIT_TARGET,
        target_id=after.id,
        details={"from": before.status.value, "to": after.status.value},
    )


def _a_contributor(account: AppUser) -> None:
    """Only a person's account contributes: a moderator's is the moderation's (ADR-0036)."""
    if account.kind is not UserKind.HUMAN:
        raise NotAContributorError("A moderator account does not contribute.")


async def withdraw_waiting(
    uow: UnitOfWork, contributor_id: UserId, *, now: datetime, by: UserId
) -> None:
    """Withdraw the contributions of a deleted account that wait for their checks or for a
    moderator (S25): it sends nothing more to be checked or decided. Those the checks took stay
    as they are (ADR-0032, 12).

    Called by the deletion (``by``: who asked for it), which holds the account first (the lock
    rule, ADR-0033).
    """
    for waiting in await uow.contributions.lock_waiting(contributor_id):
        withdrawn = replace(
            waiting.apply(ContributionEvent.WITHDRAW),
            decided_at=now,
            decision_reason=WITHDRAWN_BY_DELETION,
        )
        await uow.contributions.set_status(withdrawn)
        await audit_transition(uow, waiting, withdrawn, by=by)


@dataclass(frozen=True, slots=True)
class ContributionView:
    """A contribution as its contributor sees it: what it proposes, who it names, and where its
    checks stand (ADR-0034 point 12). It proposes the words of a person (``entry``) or a person
    the site does not know (``proposed_person``, S24)."""

    contribution: Contribution
    entry: EntryV1 | None  # the words proposed; None for a person proposal
    # The person the entry names (None if no person holds its Wikidata ID anymore), or the one
    # an accepted person proposal wrote (S25).
    person: Person | None
    attempts: int | None  # while it waits for its checks: how many times they were tried
    checks: tuple[PublicCheck, ...] = ()  # those of its last decision
    statement_id: StatementId | None = None  # the statement it published
    proposed_person: PersonProposal | None = None  # the person proposed (S24)
    decision: "ContributorDecision | None" = None  # a moderator's, the last (S25)
    # The appeal of its contributor about the decision in force, contesting it or answered by
    # it (S25c).
    appeal: Appeal | None = None
    batch: "BatchView | None" = None  # a batch of entries (S37): what its importer reads of it


@dataclass(frozen=True, slots=True)
class BatchView:
    """A batch of entries as its importer reads it (S37, ADR-0037): its licence and its counts,
    and once accepted how many of its lines were published; never its sample."""

    header: BatchHeader
    published: int | None  # the lines its acceptance published; None while it was not accepted


# The statuses of a batch its moderator accepted: published, or withdrawn by the moderation.
_ACCEPTED = frozenset({ContributionStatus.PUBLISHED, ContributionStatus.HIDDEN_MODERATED})


def _batch(contribution: Contribution, children: Mapping[ContributionId, int]) -> BatchView | None:
    """The view of a batch, with what its acceptance published (``children``, by batch)."""
    if contribution.kind is not ContributionKind.IMPORT_BATCH:
        return None
    accepted = contribution.status in _ACCEPTED
    return BatchView(
        BatchHeader.read(contribution.payload),
        children.get(contribution.id, 0) if accepted else None,
    )


def own_checks(
    contribution: Contribution, checks: Iterable[VerificationCheck]
) -> tuple[PublicCheck, ...]:
    """The checks its contributor reads of a contribution: none of a batch, whose checks are
    those of its sample, which its importer never learns (S37)."""
    if contribution.kind is ContributionKind.IMPORT_BATCH:
        return ()
    return public_checks(checks)


@dataclass(frozen=True, slots=True)
class ContributorDecision:
    """A moderator's decision on a contribution, as its contributor reads it (S25): the facts
    only if they were written for them; the moderator is never named. ``appealable_until``:
    the last day it may be appealed, while it may (S25c); ``final``: it answers an appeal."""

    id: ModerationActionId
    action: ModerationActionKind
    facts: str | None
    ground: str
    decided_at: datetime
    automated: bool
    appealable_until: date | None = None
    final: bool = False


async def _for_the_contributor(
    uow: UnitOfWork, decision: ModerationAction, *, now: datetime
) -> ContributorDecision:
    if decision.created_at is None:  # read from the database: set
        raise LookupError("a decision without its time")
    stands = await standing(uow, decision, in_force=decision, now=now)
    return ContributorDecision(
        id=decision.id,
        action=decision.action,
        facts=decision.facts_and_circumstances if decision.sent_to_author else None,
        ground=decision.legal_or_policy_ground,
        decided_at=decision.created_at,
        automated=decision.automated,
        appealable_until=stands.appealable_until,
        final=stands.final,
    )


def _entry(contribution: Contribution) -> EntryV1 | None:
    """The entry a statement proposal keeps; None for a person proposal or a batch (S37)."""
    if contribution.kind is not ContributionKind.ADD_STATEMENT:
        return None
    return stored_entry(contribution.payload)


def _proposed_person(contribution: Contribution) -> PersonProposal | None:
    if contribution.kind is not ContributionKind.ADD_PERSON:
        return None
    return PersonProposal.from_payload(contribution.payload)


async def _persons_of(uow: UnitOfWork, found: Sequence[Contribution]) -> dict[str, Person]:
    """The persons the statement proposals of ``found`` name, by Wikidata ID."""
    qids = {entry.person.wikidata_qid for entry in map(_entry, found) if entry is not None}
    return dict(await uow.persons.by_wikidata_qids(qids)) if qids else {}


async def _views(
    uow: UnitOfWork,
    found: Sequence[Contribution],
    persons: Mapping[str, Person],
    *,
    now: datetime,
) -> list[ContributionView]:
    """The views of ``found``, with the persons their entries name (by Wikidata ID), at
    ``now`` (whether a decision may still be appealed)."""
    ids = [each.id for each in found]
    appeals = await uow.appeals.latest_of(ids)
    checks: dict[ContributionId, list[VerificationCheck]] = {}
    for check in await uow.checks.of_contributions(ids):
        checks.setdefault(check.contribution_id, []).append(check)
    attempts = await uow.steps.attempts(CONTRIBUTION_ENTITY, ids, VERIFY_STEP)
    written = await uow.statements.written_by(ids)
    children = await uow.contributions.count_children(
        [each.id for each in found if each.kind is ContributionKind.IMPORT_BATCH]
    )
    accepted = await _accepted_persons(uow, found)
    views = []
    for each in found:
        entry = _entry(each)
        in_force = await _in_force(uow, each)
        # A person proposal waits for a moderator, not for checks: no attempt to count.
        waiting = each.status is ContributionStatus.SUBMITTED and entry is not None
        views.append(
            ContributionView(
                each,
                entry,
                accepted.get(each.id) if entry is None else persons.get(entry.person.wikidata_qid),
                attempts=attempts.get(each.id, 0) if waiting else None,
                checks=own_checks(each, checks.get(each.id, ())),
                statement_id=await _public(
                    uow,
                    written.get(each.id) if each.status is ContributionStatus.PUBLISHED else None,
                ),
                proposed_person=_proposed_person(each),
                decision=(
                    None if in_force is None else await _for_the_contributor(uow, in_force, now=now)
                ),
                appeal=_about(appeals.get(each.id), in_force),
                batch=_batch(each, children),
            )
        )
    return views


async def _accepted_persons(
    uow: UnitOfWork, found: Sequence[Contribution]
) -> dict[ContributionId, Person]:
    """The persons the accepted person proposals of ``found`` wrote, while a reader sees them
    (S25)."""
    accepted = [
        each.id
        for each in found
        if each.kind is ContributionKind.ADD_PERSON and each.status is ContributionStatus.PUBLISHED
    ]
    persons: dict[ContributionId, Person] = {}
    for contribution_id, person_id in (await uow.persons.written_by(accepted)).items():
        person = await uow.persons.get(person_id)
        if person is not None and person.status is PersonStatus.ACTIVE:
            persons[contribution_id] = person
    return persons


async def _in_force(uow: UnitOfWork, contribution: Contribution) -> ModerationAction | None:
    """The decision in force on the contribution: the last a moderator took on the statement it
    published (S25c), else the last on the contribution itself, if any, whatever came after it
    (an appeal reopens it, and the decision stays shown with it)."""
    if contribution.status is ContributionStatus.PUBLISHED:
        written = await uow.statements.written_by([contribution.id])
        statement_id = written.get(contribution.id)
        if statement_id is not None:
            on_statement = await uow.moderation_actions.on_target(
                DecisionTarget.STATEMENT, statement_id
            )
            if on_statement:
                return on_statement[-1]
    found = await uow.moderation_actions.on_target(DecisionTarget.CONTRIBUTION, contribution.id)
    return found[-1] if found else None


async def _public(uow: UnitOfWork, statement_id: StatementId | None) -> StatementId | None:
    """The statement, while a reader sees it: a link to it then leads somewhere (S25c)."""
    if statement_id is None or await uow.statements.get_public(statement_id) is None:
        return None
    return statement_id


def _about(appeal: Appeal | None, decision: ModerationAction | None) -> Appeal | None:
    """The appeal, when it is about the decision in force: it contests it, or that decision
    answered it. An older one is not shown next to a newer decision."""
    if appeal is None or decision is None:
        return None
    return appeal if decision.id in {appeal.decision_id, appeal.outcome_id} else None


@dataclass(frozen=True, slots=True)
class ContributionPage:
    """A page of an account's contributions, newest first; where the next one starts."""

    views: Sequence[ContributionView]
    next_cursor: ContributionCursor | None


class Contributions:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        max_quote_chars: int,
        limit: int = 20,
        limit_regular: int = 100,
        window_s: int = 24 * 3600,
        tier_rule: TierRule | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._max_quote_chars = max_quote_chars
        # Per account, whatever became of them: withdrawing one frees no room. A regular account
        # may send more than a new one (ADR-0034 point 5).
        self._limits = {
            ContributorTier.NEW: ClientLimit(limit, window_s),
            ContributorTier.REGULAR: ClientLimit(limit_regular, window_s),
        }
        self._tier_rule = tier_rule or TierRule()
        self._clock = clock

    async def submit(
        self, contributor: AppUser, *, person_id: PersonId, proposal: StatementProposal
    ) -> ContributionView:
        """Store the proposal of ``contributor``, waiting for its checks.

        Raises:
            ProposalRefusedError: If the proposal breaks a rule; its field says where. The
                message never holds what was sent.
            RateLimitedError: If the account already sent the limit of its tier in the window.
            AccountGoneError: If the account was deleted while the submission waited for it.
            OutdatedTermsError: If the account has not accepted the current CGU.
            NotAContributorError: If the account is not a person's.
        """
        _a_contributor(contributor)
        now = self._clock()
        async with self._uow_factory() as uow:
            # The account first, then what is changed. Held, the account's contributions are
            # counted right: two at once cannot both pass.
            account = await hold_contributor(uow, contributor)
            await on_current_terms(uow, account)
            await self._within_limit(uow, account, now=now)
            person = await uow.persons.get(person_id)
            # A person a reader can see: one proposed or refused is answered as unknown.
            if (
                person is None
                or person.status is not PersonStatus.ACTIVE
                or person.wikidata_qid is None
            ):
                raise ProposalRefusedError(
                    ("person_id",), NO_SUCH_PERSON, ProposalRefusal.UNKNOWN_PERSON
                )
            entry = proposal_entry(
                proposal,
                wikidata_qid=person.wikidata_qid,
                submitted_at=now,
                max_quote_chars=self._max_quote_chars,
            )
            contribution = Contribution(
                id=ContributionId(uuid7()),
                contributor_id=contributor.id,
                kind=ContributionKind.ADD_STATEMENT,
                payload=entry.to_json_dict(),
                created_at=now,
                payload_schema_version=PAYLOAD_VERSION,
            )
            await uow.contributions.add(contribution)
            await uow.commit()
        return ContributionView(contribution, entry, person, attempts=0)

    async def _within_limit(self, uow: UnitOfWork, account: AppUser, *, now: datetime) -> None:
        """Per account and per window, whatever became of its contributions: withdrawing one
        frees no room.

        Raises:
            RateLimitedError: If the account already sent the limit of its tier.
        """
        tier = contributor_tier(
            await uow.contributions.record_of(account), now=now, rule=self._tier_rule
        )
        limit = self._limits[tier]
        count, oldest = await uow.contributions.recent(account.id, since=limit.since(now))
        limit.check(count, oldest, now=now)

    async def propose_person(
        self, contributor: AppUser, proposal: PersonProposal
    ) -> ContributionView:
        """Store a person proposed by ``contributor``, waiting for a moderator (S25). Nothing
        about the person is written before.

        Raises:
            ProposalRefusedError: If the proposal breaks a rule; its field says where.
            KnownPersonError: If its Wikidata ID is a person the site shows.
            RateLimitedError: If the account already sent the limit of its tier in the window.
            AccountGoneError: If the account was deleted while the proposal waited for it.
            OutdatedTermsError: If the account has not accepted the current CGU.
            NotAContributorError: If the account is not a person's.
        """
        _a_contributor(contributor)
        now = self._clock()
        async with self._uow_factory() as uow:
            account = await hold_contributor(uow, contributor)
            await on_current_terms(uow, account)
            await self._within_limit(uow, account, now=now)
            checked = checked_person_proposal(proposal)
            if checked.wikidata_qid is not None:
                known = await uow.persons.get_by_wikidata_qid(checked.wikidata_qid)
                # Only a person a reader sees: one proposed or refused is answered as unknown.
                if known is not None and known.status is PersonStatus.ACTIVE:
                    raise KnownPersonError(known.id)
            contribution = Contribution(
                id=ContributionId(uuid7()),
                contributor_id=contributor.id,
                kind=ContributionKind.ADD_PERSON,
                payload=checked.payload(),
                created_at=now,
                payload_schema_version=PERSON_PROPOSAL_VERSION,
            )
            await uow.contributions.add(contribution)
            await uow.commit()
        return ContributionView(contribution, None, None, attempts=None, proposed_person=checked)

    async def list(
        self, contributor: AppUser, *, after: ContributionCursor | None, limit: int
    ) -> ContributionPage:
        """The contributions of ``contributor``, newest first, from just after ``after``."""
        async with self._uow_factory() as uow:
            found = await uow.contributions.list_for_contributor(
                contributor.id, after=after, limit=limit + 1
            )
            page = found[:limit]
            views = await _views(uow, page, await _persons_of(uow, page), now=self._clock())
        last = page[-1] if len(found) > limit else None
        return ContributionPage(
            views, None if last is None else ContributionCursor(last.created_at, last.id)
        )

    async def get(self, contributor: AppUser, contribution_id: ContributionId) -> ContributionView:
        """A contribution of ``contributor``.

        Raises:
            NotFoundError: If there is none of this ID, or it is another account's: the two
                are answered the same.
        """
        async with self._uow_factory() as uow:
            found = await uow.contributions.get_for_contributor(contribution_id, contributor.id)
            if found is None:
                raise NotFoundError("no such contribution of this account")
            [view] = await _views(uow, [found], await _persons_of(uow, [found]), now=self._clock())
        return view

    async def withdraw(
        self, contributor: AppUser, contribution_id: ContributionId
    ) -> ContributionView:
        """Withdraw a contribution of ``contributor`` that waits for its checks or for a
        moderator (S25).

        Raises:
            NotFoundError: If there is none of this ID, or it is another account's.
            InvalidTransition: If it does not wait: its checks are running, it was decided or
                withdrawn.
            AccountGoneError: If the account was deleted while the withdrawal waited for it.
        """
        async with self._uow_factory() as uow:
            await hold_contributor(uow, contributor)
            found = await uow.contributions.lock_for_contributor(contribution_id, contributor.id)
            if found is None:
                raise NotFoundError("no such contribution of this account")
            # Reopened by its appeal (S25c), it waits for the answer: withdrawn, it would lift
            # the refusal the appeal contests. The deletion of the account still withdraws it.
            if await uow.appeals.lock_open(found.id) is not None:
                raise InvalidTransition(found.status, ContributionEvent.WITHDRAW)
            withdrawn = replace(
                found.apply(ContributionEvent.WITHDRAW),
                decided_at=self._clock(),
                decision_reason=WITHDRAWN,
            )
            await uow.contributions.set_status(withdrawn)
            await audit_transition(uow, found, withdrawn, by=contributor.id)
            entry = _entry(withdrawn)
            person = (
                None
                if entry is None
                else await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
            )
            await uow.commit()
        return ContributionView(
            withdrawn,
            entry,
            person,
            attempts=None,
            proposed_person=_proposed_person(withdrawn),
            batch=_batch(withdrawn, {}),
        )

    async def appeal(
        self,
        contributor: AppUser,
        contribution_id: ContributionId,
        *,
        decision_id: ModerationActionId,
        explanation: str,
    ) -> ContributionView:
        """Contest ``decision_id``, the decision the contribution's page shows (S25c): the
        contribution waits for a moderator again, with the appeal. Once per decision, within its
        window; never the answer to an appeal. No acceptance of the CGU of today is needed.

        Raises:
            InvariantViolationError: If the explanation is blank, too long or holds a character
                nobody sees. The message never holds it.
            NotAContributorError: If the account is not a person's.
            NotFoundError: If there is no such contribution of this account.
            AppealRefusedError: If the decision in force cannot be appealed now, or is not the
                one shown (``code`` says why). Nothing is written.
            AccountGoneError: If the account was deleted while the appeal waited for it.
        """
        _a_contributor(contributor)
        explanation = clean_explanation(explanation)
        now = self._clock()
        async with self._uow_factory() as uow:
            # The account first, then the contribution (the lock rule, ADR-0033): two appeals
            # at once, or an appeal and a decision, run in turn.
            await hold_contributor(uow, contributor)
            found = await uow.contributions.lock_for_contributor(contribution_id, contributor.id)
            if found is None:
                raise NotFoundError("no such contribution of this account")
            decision = await _in_force(uow, found)
            if decision is None:  # decided by its checks, or not yet
                raise AppealRefusedError(AppealRefusal.NOT_APPEALABLE)
            refusal = appealable(
                decision,
                shown=decision_id,
                now=now,
                appealed=await uow.appeals.of_decision(decision.id) is not None,
                answers_an_appeal=await uow.appeals.answers_an_appeal(decision.id),
            )
            if refusal is not None:
                raise AppealRefusedError(refusal)
            appeal = Appeal(
                id=AppealId(uuid7()),
                decision_id=decision.id,
                contribution_id=found.id,
                appellant_id=contributor.id,
                explanation=explanation,
            )
            await uow.appeals.add(appeal)
            if decision.action is ModerationActionKind.REJECT:
                # Its refusal stays as decided (its time counts in the tier) until it is
                # answered. A hidden statement's appeal waits on the moderators' desk (S25c):
                # its contribution stays published; so does a withdrawn batch (S37).
                reopened = found.apply(ContributionEvent.APPEAL)
                await uow.contributions.set_status(reopened)
                await audit_transition(uow, found, reopened, by=contributor.id)
            await uow.audit.record(
                "appeal.received",
                actor_id=contributor.id,
                target_type=APPEAL_AUDIT_TARGET,
                target_id=appeal.id,
                details={"decision_id": str(decision.id)},  # never what it says
            )
            await uow.commit()
        return await self.get(contributor, contribution_id)
