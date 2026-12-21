# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the persons contributors propose (roadmap S25, ADR-0036).

A person is accepted on their Wikidata item, read before the decision and outside its
transaction: they are then written like one of the registry's, in the community layer, on a
moderator's decision (``public_figure_basis``), with the proposal as the basis of their first
version. Their names for attribution are the one the moderator chose and nothing else: checked
aliases and accounts on X stay in persons.yaml, whose later entry adopts the row. A refusal
writes nothing about the person. Every call re-reads the moderator's account.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from paroles.application.appeals import close_appeal
from paroles.application.contributions import audit_transition
from paroles.application.notify_decisions import DecisionNotifier
from paroles.application.registry import (
    PERSON_WRITES,
    check_reference,
    directory_person,
    kept_reference,
)
from paroles.application.review_contributions import (
    QUEUE_PAGE,
    current_moderator,
    held_for_decision,
    open_appeals,
    record_decision,
    refused_at,
)
from paroles.application.verify_contributions import WorkLog
from paroles.domain.appeal import Appeal
from paroles.domain.contribution import ContributionCursor, ContributionEvent
from paroles.domain.entities import AppUser, Contribution, Person
from paroles.domain.enums import (
    ContributionKind,
    DataLayer,
    DecisionTarget,
    ModerationActionKind,
    PersonKind,
    PersonStatus,
    UserKind,
)
from paroles.domain.errors import (
    ChangedSincePreviewError,
    KnownPersonError,
    NotFoundError,
    PersonNotAcceptableError,
    PersonRefusal,
)
from paroles.domain.ids import ContributionId, ModerationActionId, PersonId, uuid7
from paroles.domain.moderation import ModerationAction, clean_reasons
from paroles.domain.person_proposal import PersonProposal
from paroles.ports.person_directory import DirectoryPerson, PersonDirectory
from paroles.ports.repositories import ChangeContext, UnitOfWork

ACCEPTED = "accepted by the moderation"  # the decision's and the first version's fixed words
REFUSED = "refused by the moderation"
PUBLIC_FIGURE_BASIS = "moderator_decision"


def _silent(event: str, /, **fields: str | int) -> None:
    """A log that says nothing."""


@dataclass(frozen=True, slots=True)
class PersonDecision:
    """A decision on a proposed person: the proposal as decided, the person an acceptance
    wrote, and the decision itself."""

    contribution: Contribution
    person_id: PersonId | None
    action: ModerationAction


@dataclass(frozen=True, slots=True)
class ProposedPerson:
    """A proposed person as a moderator reads them: what the proposal says, who sent it, the
    person of the site who already holds its Wikidata item (added since), and the decisions
    taken on it."""

    contribution: Contribution
    proposal: PersonProposal
    contributor_handle: str
    account_deleted: bool
    known: Person | None
    decisions: tuple[ModerationAction, ...] = ()
    appeal: Appeal | None = None  # the open appeal that proposed it again (S25c)


@dataclass(frozen=True, slots=True)
class ProposedPersons:
    items: tuple[ProposedPerson, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class PersonPreview:
    """A Wikidata item as an acceptance would read it (None: Wikidata has no such item), and
    the person of the site who already holds it. Nothing of it is stored."""

    qid: str
    item: DirectoryPerson | None
    known: Person | None
    reference_known: Person | None = None  # who holds the reference already, if another

    @property
    def an_actor_ref(self) -> str | None:
        """The Assembly reference an acceptance would keep (shown: the moderator checks it)."""
        return None if self.item is None else kept_reference(self.item)


def _shown(person: Person | None) -> Person | None:
    """A person the site shows (active), or None."""
    return person if person is not None and person.status is PersonStatus.ACTIVE else None


class DecidePersons:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        directory: PersonDirectory,
        clock: Callable[[], datetime],
        notifier: DecisionNotifier | None = None,
        log: WorkLog = _silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._directory = directory
        self._clock = clock
        self._notifier = notifier
        self._log = log

    async def queue(
        self, moderator: AppUser, *, cursor: str | None, limit: int = QUEUE_PAGE
    ) -> ProposedPersons:
        """A page of the persons that wait for a moderator, oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else ContributionCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.contributions.proposed_persons(after=after, limit=limit + 1)
            shown = found[:limit]
            items = tuple([await _read(uow, each) for each in shown])
        last = shown[-1] if len(found) > limit else None
        return ProposedPersons(
            items=items,
            next_cursor=None
            if last is None
            else ContributionCursor(last.created_at, last.id).encode(),
        )

    async def item(self, moderator: AppUser, contribution_id: ContributionId) -> ProposedPerson:
        """The proposed person as a moderator reads them, with the decisions taken.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such person proposed by a person's account.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            read = await _read(uow, await _proposed(uow, contribution_id))
            decisions = await uow.moderation_actions.on_target(
                DecisionTarget.CONTRIBUTION, contribution_id
            )
        return replace(read, decisions=tuple(decisions))

    async def preview(
        self, moderator: AppUser, contribution_id: ContributionId, *, qid: str
    ) -> PersonPreview:
        """The item ``qid`` as an acceptance of the proposed person would read it.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such person proposed by a person's account.
            DirectoryError: If Wikidata cannot be read.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            await _proposed(uow, contribution_id)
        found = (await self._directory.fetch([qid])).get(qid)
        reference = None if found is None else kept_reference(found)
        async with self._uow_factory() as uow:
            known = await uow.persons.get_by_wikidata_qid(qid)
            holder = None if reference is None else await uow.persons.get_by_an_actor_ref(reference)
        return PersonPreview(
            qid=qid,
            item=found,
            known=_shown(known),
            reference_known=None
            if holder is None or holder.wikidata_qid == qid
            else _shown(holder),
        )

    async def accept(
        self,
        moderator: AppUser,
        contribution_id: ContributionId,
        *,
        qid: str,
        display_name: str,
        kind: PersonKind,
        an_actor_ref: str | None,
        facts: str,
        ground: str,
    ) -> PersonDecision:
        """Write the proposed person as their Wikidata item ``qid`` gives them, under
        ``display_name``; the decision keeps both reasons. ``an_actor_ref``: the Assembly
        reference the moderator read in the preview, the one the person keeps.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such person proposed by a person's account.
            DirectoryError: If Wikidata cannot be read (nothing is written).
            PersonNotAcceptableError: If ``qid`` is no item of a human being, or
                ``display_name`` none of its labels.
            InvalidTransition: If the proposal no longer waits for a moderator.
            AccountGoneError: If its account was deleted.
            KnownPersonError: If the item is already a person of the site (their ID).
            AssemblyReferenceTakenError: If its Assembly reference is another person's.
            ChangedSincePreviewError: If the item's reference is no longer ``an_actor_ref``
                (nothing is written: the moderator reads the item again).
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            await _proposed(uow, contribution_id)
        found = _acceptable((await self._directory.fetch([qid])).get(qid), display_name)
        if kept_reference(found) != an_actor_ref:
            raise ChangedSincePreviewError(
                "the item's Assembly reference changed since it was read"
            )
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            proposal = await _proposed(uow, contribution_id)
            _, contribution, appeal = await held_for_decision(
                uow, proposal, ContributionEvent.APPROVE
            )
            # After the account and the proposal: another acceptance, or the registry sync,
            # waits here, then finds the person this one writes (by item, by reference).
            await uow.locks.hold((PERSON_WRITES,))
            existing = await uow.persons.get_by_wikidata_qid(qid)
            if existing is not None and existing.status is PersonStatus.ACTIVE:
                raise KnownPersonError(existing.id)
            # One item, one person: a row left proposed or refused under it is the one written.
            person = directory_person(
                found,
                existing=existing,
                display_name=display_name,
                kind=kind,
                layer=DataLayer.COMMUNITY,
                public_figure_basis=PUBLIC_FIGURE_BASIS,
                created_by=contribution.contributor_id,
            )
            await check_reference(uow, person)
            context = ChangeContext(
                author_id=decider.id, reason=ACCEPTED, contribution_id=contribution.id
            )
            if existing is None:
                await uow.persons.add(person, context)
            else:
                await uow.persons.update(person, context)
            accepted = replace(
                contribution.apply(ContributionEvent.APPROVE),
                decided_at=now,
                decision_reason=ACCEPTED,
            )
            await uow.contributions.set_status(accepted)
            await audit_transition(uow, contribution, accepted, by=decider.id)
            decided = await record_decision(
                uow,
                ModerationAction(
                    id=ModerationActionId(uuid7()),
                    target_type=DecisionTarget.CONTRIBUTION,
                    target_id=contribution.id,
                    action=ModerationActionKind.APPROVE,
                    facts_and_circumstances=facts,
                    legal_or_policy_ground=ground,
                    decided_by=decider.id,
                    sent_to_author=True,
                ),
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return PersonDecision(accepted, person.id, decided)

    async def reject(
        self, moderator: AppUser, contribution_id: ContributionId, *, facts: str, ground: str
    ) -> PersonDecision:
        """Refuse the proposed person: nothing is written about them; the decision keeps both
        reasons, its facts written for the contributor.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such person proposed by a person's account.
            InvalidTransition: If the proposal no longer waits for a moderator.
        """
        facts, ground = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            proposal = await _proposed(uow, contribution_id)
            account, contribution, appeal = await held_for_decision(
                uow, proposal, ContributionEvent.REJECT
            )
            refused = replace(
                contribution.apply(ContributionEvent.REJECT),
                decided_at=refused_at(contribution, appeal, now=now),
                decision_reason=REFUSED,
            )
            await uow.contributions.set_status(refused)
            await audit_transition(uow, contribution, refused, by=decider.id)
            decided = await record_decision(
                uow,
                ModerationAction(
                    id=ModerationActionId(uuid7()),
                    target_type=DecisionTarget.CONTRIBUTION,
                    target_id=contribution.id,
                    action=ModerationActionKind.REJECT,
                    facts_and_circumstances=facts,
                    legal_or_policy_ground=ground,
                    decided_by=decider.id,
                    sent_to_author=account.deleted_at is None,  # else no one to write to
                ),
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return PersonDecision(refused, None, decided)

    async def _tell(self, decided: ModerationAction) -> None:
        """The decision in the log (by its IDs), then the contributor told, once it is
        committed: a mail that does not leave is sent again by the daily job."""
        self._log(
            "moderation_decided",
            action=decided.action.value,
            contribution=str(decided.target_id),
            decision=str(decided.id),
        )
        if self._notifier is not None:
            await self._notifier.notify(decided.id)


async def _read(uow: UnitOfWork, contribution: Contribution) -> ProposedPerson:
    proposal = PersonProposal.from_payload(contribution.payload)
    contributor = await uow.users.get(contribution.contributor_id)
    if contributor is None:  # a foreign key: never
        raise LookupError("a contribution without its account")
    known = (
        None
        if proposal.wikidata_qid is None
        else await uow.persons.get_by_wikidata_qid(proposal.wikidata_qid)
    )
    return ProposedPerson(
        contribution=contribution,
        proposal=proposal,
        contributor_handle=contributor.handle,
        account_deleted=contributor.deleted_at is not None,
        known=_shown(known),
        appeal=(await open_appeals(uow, [contribution.id])).get(contribution.id),
    )


def _acceptable(found: DirectoryPerson | None, display_name: str) -> DirectoryPerson:
    """The item of a human being, of which ``display_name`` is a label (as written).

    Raises:
        PersonNotAcceptableError: If it is not.
    """
    if found is None:
        raise PersonNotAcceptableError(PersonRefusal.NOT_IN_WIKIDATA)
    if not found.is_human:
        raise PersonNotAcceptableError(PersonRefusal.NOT_A_HUMAN)
    if display_name not in found.labels.values():
        raise PersonNotAcceptableError(PersonRefusal.NOT_A_LABEL)
    return found


async def _proposed(uow: UnitOfWork, contribution_id: ContributionId) -> Contribution:
    """A person proposed by a person's account.

    Raises:
        NotFoundError: If there is none of this ID.
    """
    found = await uow.contributions.get(contribution_id)
    if found is None or found.kind is not ContributionKind.ADD_PERSON:
        raise NotFoundError("no such person proposal")
    contributor = await uow.users.get(found.contributor_id)
    if contributor is None or contributor.kind is not UserKind.HUMAN:
        raise NotFoundError("no such person proposal")
    return found
