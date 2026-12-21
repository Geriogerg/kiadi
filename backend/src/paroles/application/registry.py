# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bring the persons of the curated registry into the database, completed by a directory.

The registry (``data/registry/persons.yaml``) says who is covered and under which name; the
directory (Wikidata) adds search aliases, citizenship, dated affiliations, the National
Assembly reference and accounts on X. Aliases usable for speaker attribution come from the
registry only, and so do the checked accounts on X (ADR-0034 point 15).

Each person created or changed is a contribution of the registry bot, so the change is
traceable like any other. A person whose data did not change is not written at all.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, fields, replace
from datetime import date, datetime
from enum import StrEnum

from paroles.application.seed import REGISTRY_BOT_HANDLE
from paroles.domain.contribution import ContributionEvent
from paroles.domain.entities import AppUser, Contribution, Person, PersonAffiliation
from paroles.domain.enums import (
    ContributionKind,
    DataLayer,
    DatePrecision,
    PersonKind,
    PersonStatus,
)
from paroles.domain.errors import AssemblyReferenceTakenError, NotFoundError
from paroles.domain.ids import ContributionId, PersonId, UserId, uuid7
from paroles.domain.registry import AffiliationOverride, RegistryPerson
from paroles.ports.person_directory import DirectoryPerson, PersonDirectory
from paroles.ports.repositories import ChangeContext, UnitOfWork

SOURCE_WIKIDATA = "wikidata"
SOURCE_REGISTRY = "registry"
PUBLIC_FIGURE_BASIS = "wikidata"
DECISION_REASON = "curated registry entry with a Wikidata item"


class SyncAction(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    # The directory has no item for this QID: nothing is written but, for a person already
    # there, what persons.yaml alone decides (checked aliases and accounts on X).
    NOT_FOUND = "not_found"


@dataclass(frozen=True, slots=True)
class AccountChanges:
    """The accounts on X a list gains and loses."""

    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()

    @classmethod
    def between(cls, before: tuple[str, ...], after: tuple[str, ...]) -> "AccountChanges":
        return cls(
            added=tuple(item for item in after if item not in before),
            removed=tuple(item for item in before if item not in after),
        )


@dataclass(frozen=True, slots=True)
class PersonSync:
    """What the sync did, or would do, for one registry entry."""

    qid: str
    display_name: str
    action: SyncAction
    changed_fields: tuple[str, ...] = ()
    affiliations: int = 0
    affiliations_added: int = 0
    affiliations_removed: int = 0
    x_accounts: AccountChanges = AccountChanges()
    x_accounts_wikidata: AccountChanges = AccountChanges()


@dataclass(frozen=True, slots=True)
class SyncReport:
    results: tuple[PersonSync, ...]
    dry_run: bool

    def count(self, action: SyncAction) -> int:
        return sum(1 for result in self.results if result.action is action)


def _sorted_names(names: set[str], display_name: str) -> tuple[str, ...]:
    return tuple(sorted(names - {display_name}, key=lambda name: (name.casefold(), name)))


def _accounts(handles: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(set(handles), key=lambda handle: (handle.casefold(), handle)))


def _typed_precision(day: date | None, stated: DatePrecision | None) -> DatePrecision | None:
    """A date typed in the registry is an exact day unless the entry says otherwise."""
    if day is None:
        return None
    return stated or DatePrecision.DAY


def _affiliations(
    found: DirectoryPerson, typed: Iterable[AffiliationOverride]
) -> tuple[PersonAffiliation, ...]:
    affiliations = {
        PersonAffiliation(
            org_label=item.org_label,
            org_wikidata_qid=item.org_wikidata_qid,
            role=item.role,
            start_date=item.start_date,
            end_date=item.end_date,
            source=SOURCE_WIKIDATA,
            start_precision=item.start_precision,
            end_precision=item.end_precision,
        )
        for item in found.affiliations
    } | {
        PersonAffiliation(
            org_label=item.org_label,
            org_wikidata_qid=item.org_wikidata_qid,
            role=item.role,
            start_date=item.start_date,
            end_date=item.end_date,
            source=SOURCE_REGISTRY,
            start_precision=_typed_precision(item.start_date, item.start_precision),
            end_precision=_typed_precision(item.end_date, item.end_precision),
        )
        for item in typed
    }
    return Person.ordered(affiliations)


def directory_person(
    found: DirectoryPerson,
    *,
    existing: Person | None,
    display_name: str,
    kind: PersonKind,
    layer: DataLayer,
    public_figure_basis: str,
    created_by: UserId,
    in_mvp_scope: bool = False,
    country_codes: Iterable[str] = (),
    match_aliases: Iterable[str] = (),
    x_accounts: Iterable[str] = (),
    x_accounts_excluded: Iterable[str] = (),
    typed_affiliations: Iterable[AffiliationOverride] = (),
) -> Person:
    """An active person as the directory gives them, under ``display_name``: Wikidata's names
    and aliases for search only, its citizenship, its affiliations, its single Assembly
    reference, its accounts on X (shown, never trusted). What a maintainer checked in
    persons.yaml (``match_aliases``, ``x_accounts``, ``typed_affiliations``) comes only from
    there. ``existing``: the row this person replaces, whose ID, languages, Senate reference and
    first author are kept. Used by the registry sync and by a moderator's acceptance (S25).
    """
    excluded = {handle.casefold() for handle in x_accounts_excluded}
    return Person(
        id=existing.id if existing else PersonId(uuid7()),
        display_name=display_name,
        kind=kind,
        layer=layer,
        wikidata_qid=found.qid,
        status=PersonStatus.ACTIVE,
        search_aliases=_sorted_names({*found.labels.values(), *found.aliases}, display_name),
        match_aliases=_sorted_names(set(match_aliases), display_name),
        x_accounts=_accounts(x_accounts),
        x_accounts_wikidata=_accounts(
            handle for handle in found.x_accounts if handle.casefold() not in excluded
        ),
        country_codes=tuple(sorted({*country_codes, *found.country_codes})),
        languages=existing.languages if existing else (),
        an_actor_ref=kept_reference(found),
        senat_ref=existing.senat_ref if existing else None,
        is_in_mvp_scope=in_mvp_scope,
        created_by=existing.created_by if existing else created_by,
        public_figure_basis=public_figure_basis,
        affiliations=_affiliations(found, typed_affiliations),
    )


def _match_aliases(entry: RegistryPerson) -> tuple[str, ...]:
    """Aliases checked by a maintainer in the registry; nothing from the directory."""
    return _sorted_names(set(entry.overrides.match_aliases), entry.display_name)


def _desired(
    entry: RegistryPerson, found: DirectoryPerson, existing: Person | None, bot: AppUser
) -> Person:
    return directory_person(
        found,
        existing=existing,
        display_name=entry.display_name,
        kind=entry.kind,
        layer=DataLayer.CURATED,
        public_figure_basis=PUBLIC_FIGURE_BASIS,
        created_by=bot.id,
        in_mvp_scope=entry.in_mvp_scope,
        country_codes=entry.country_codes,
        match_aliases=entry.overrides.match_aliases,
        x_accounts=entry.overrides.x_accounts,
        x_accounts_excluded=entry.overrides.x_accounts_excluded,
        typed_affiliations=entry.overrides.affiliations,
    )


def _changed_fields(before: Person, after: Person) -> tuple[str, ...]:
    return tuple(
        field.name
        for field in fields(Person)
        if getattr(before, field.name) != getattr(after, field.name)
    )


async def _record_contribution(
    uow: UnitOfWork,
    bot: AppUser,
    *,
    person: Person,
    existing: Person | None,
    changed: tuple[str, ...],
    now: Callable[[], datetime],
) -> ChangeContext:
    moment = now()
    # There is no separate kind for an update: `add_person` with a target means "registry
    # update of an existing person". The payload (origin, changed_fields) tells them apart.
    contribution = Contribution(
        id=ContributionId(uuid7()),
        contributor_id=bot.id,
        kind=ContributionKind.ADD_PERSON,
        payload={
            "origin": "registry_sync",
            "wikidata_qid": person.wikidata_qid,
            "display_name": person.display_name,
            "changed_fields": list(changed),
        },
        created_at=moment,
        target_type="person" if existing else None,
        target_id=existing.id if existing else None,
    )
    contribution = contribution.apply(ContributionEvent.START_AUTO_CHECKS)
    contribution = contribution.apply(ContributionEvent.AUTO_PUBLISH)
    contribution = replace(contribution, decided_at=moment, decision_reason=DECISION_REASON)
    await uow.contributions.add(contribution)
    reason = (
        f"registry sync: update ({', '.join(changed)})"
        if existing
        else "registry sync: new person from the curated registry"
    )
    return ChangeContext(author_id=bot.id, reason=reason, contribution_id=contribution.id)


async def _sync_one(
    entry: RegistryPerson,
    found: DirectoryPerson | None,
    uow: UnitOfWork,
    bot: AppUser,
    now: Callable[[], datetime],
) -> PersonSync:
    existing = await uow.persons.get_by_wikidata_qid(entry.qid)
    if found is None:
        return await _sync_registry_fields(entry, existing, uow, bot, now)
    person = _desired(entry, found, existing, bot)
    before = set(existing.affiliations) if existing else set()
    after = set(person.affiliations)
    changed: tuple[str, ...] = ()
    if existing is None:
        action = SyncAction.CREATED
    elif existing == person:
        action = SyncAction.UNCHANGED
    else:
        action, changed = SyncAction.UPDATED, _changed_fields(existing, person)
    if action is not SyncAction.UNCHANGED:
        await check_reference(uow, person)
        context = await _record_contribution(
            uow, bot, person=person, existing=existing, changed=changed, now=now
        )
        if existing is None:
            await uow.persons.add(person, context)
        else:
            await uow.persons.update(person, context)
    return PersonSync(
        qid=entry.qid,
        display_name=entry.display_name,
        action=action,
        changed_fields=changed,
        affiliations=len(after),
        affiliations_added=len(after - before),
        affiliations_removed=len(before - after),
        x_accounts=AccountChanges.between(
            existing.x_accounts if existing else (), person.x_accounts
        ),
        x_accounts_wikidata=AccountChanges.between(
            existing.x_accounts_wikidata if existing else (), person.x_accounts_wikidata
        ),
    )


async def _sync_registry_fields(
    entry: RegistryPerson,
    existing: Person | None,
    uow: UnitOfWork,
    bot: AppUser,
    now: Callable[[], datetime],
) -> PersonSync:
    """A person the directory no longer gives: the fields persons.yaml alone decides are written
    all the same (an account taken out stops publishing alone, ADR-0034 point 15); the rest
    waits for the item."""
    not_found = PersonSync(entry.qid, entry.display_name, SyncAction.NOT_FOUND)
    if existing is None:
        return not_found
    person = replace(
        existing,
        match_aliases=_match_aliases(entry),
        x_accounts=_accounts(entry.overrides.x_accounts),
    )
    if person == existing:
        return not_found
    changed = _changed_fields(existing, person)
    context = await _record_contribution(
        uow, bot, person=person, existing=existing, changed=changed, now=now
    )
    await uow.persons.update(person, context)
    return replace(
        not_found,
        changed_fields=changed,
        x_accounts=AccountChanges.between(existing.x_accounts, person.x_accounts),
    )


def kept_reference(found: DirectoryPerson) -> str | None:
    """The Assembly reference a person written from the item keeps: the item's only one (two or
    more: none, an attribution by a wrong one would give words to another person)."""
    return found.an_actor_refs[0] if len(found.an_actor_refs) == 1 else None


def _reference_move(
    existing: Person | None, found: DirectoryPerson | None
) -> tuple[str | None, str | None]:
    """The Assembly reference an entry's person holds now, and the one the sync gives them (the
    same when the directory has no item: only the registry's fields are written then)."""
    before = None if existing is None else existing.an_actor_ref
    return before, before if found is None else kept_reference(found)


def _write_order(moves: Sequence[tuple[str | None, str | None]]) -> list[int]:
    """The order in which to write the entries (indexes of ``moves``): an entry that takes a
    reference another one gives up comes after it, along a chain too. A cycle (a swap, or a
    rotation through more entries) has no such order: its entries keep the file's, and the
    reference check fails on the first, naming it."""
    waiting, order = list(range(len(moves))), []
    while waiting:
        given_up = {
            moves[index][0]: index
            for index in waiting
            if moves[index][0] is not None and moves[index][1] != moves[index][0]
        }
        ready = [
            index
            for index in waiting
            if moves[index][1] == moves[index][0] or given_up.get(moves[index][1], index) == index
        ]
        order.extend(ready or waiting)
        waiting = [index for index in waiting if index not in (ready or waiting)]
    return order


PERSON_WRITES = "person-writes"
"""The key of the advisory lock held while persons are written from Wikidata: by an acceptance
(S25) and by the registry sync, one at a time. Each then finds what the other wrote: one item,
one Assembly reference, one person."""


async def check_reference(uow: UnitOfWork, person: Person) -> None:
    """One Assembly reference, one person: the reference ``person`` carries is no other row's.
    Under ``PERSON_WRITES``: no other writer can give it meanwhile.

    Raises:
        AssemblyReferenceTakenError: If it is (with the ID of that person, when the site shows
            them; its message names both items and the reference, all public).
    """
    if person.an_actor_ref is None:
        return
    holder = await uow.persons.get_by_an_actor_ref(person.an_actor_ref)
    if holder is None or holder.id == person.id:
        return
    raise AssemblyReferenceTakenError(
        holder.id if holder.status is PersonStatus.ACTIVE else None,
        f"the Assembly reference {person.an_actor_ref} of {person.wikidata_qid} is already"
        f" held by {holder.wikidata_qid or holder.id}",
    )


async def sync_registry(
    entries: Sequence[RegistryPerson],
    *,
    directory: PersonDirectory,
    uow: UnitOfWork,
    now: Callable[[], datetime],
    dry_run: bool = False,
) -> SyncReport:
    """Create or update one person per registry entry, in one transaction.

    With ``dry_run``, the same work is done and then rolled back: the report says what a real
    run would write.

    Raises:
        DirectoryError: If the directory cannot be read (nothing is written).
        NotFoundError: If the registry bot account is missing (run ``paroles admin seed``).
        AssemblyReferenceTakenError: If an entry's Assembly reference stays another person's
            (nothing is written; the message names both items and the reference).
    """
    found = await directory.fetch([entry.qid for entry in entries])
    async with uow:
        bot = await uow.users.get_by_handle(REGISTRY_BOT_HANDLE)
        if bot is None:
            raise NotFoundError(
                f"the account {REGISTRY_BOT_HANDLE} does not exist: run `paroles admin seed`"
            )
        # Before any read: an acceptance (S25) waits for the sync, or the sync for it, then
        # finds the person written, under their item and their Assembly reference.
        await uow.locks.hold((PERSON_WRITES,))
        # A reference Wikidata moved from one item to another (a mistake corrected): the item
        # that gives it up is written first, so that it is free when the other one is (one
        # reference, one person, at every write). The report keeps the order of the file.
        moves = [
            _reference_move(await uow.persons.get_by_wikidata_qid(entry.qid), found.get(entry.qid))
            for entry in entries
        ]
        done = {
            index: await _sync_one(entries[index], found.get(entries[index].qid), uow, bot, now)
            for index in _write_order(moves)
        }
        results = [done[index] for index in range(len(entries))]
        if dry_run:
            await uow.rollback()
        else:
            await uow.commit()
    return SyncReport(results=tuple(results), dry_run=dry_run)
