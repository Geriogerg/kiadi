# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registry sync against an in-memory unit of work and a fake directory."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any, Self

import pytest

from paroles.application.registry import SyncAction, SyncReport, sync_registry
from paroles.application.seed import REGISTRY_BOT_HANDLE
from paroles.domain.entities import AppUser, Contribution, Person, PersonAffiliation
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    PersonKind,
    PersonStatus,
    UserKind,
)
from paroles.domain.errors import AssemblyReferenceTakenError, DirectoryError, NotFoundError
from paroles.domain.ids import uuid7
from paroles.domain.registry import RegistryPerson
from paroles.ports.person_directory import (
    ROLE_PARTY_MEMBER,
    ROLE_POSITION,
    DirectoryAffiliation,
    DirectoryPerson,
)
from paroles.ports.repositories import ChangeContext

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
A, B = "Q1000001", "Q1000002"
BOT = AppUser(id=uuid7(), kind=UserKind.BOT, handle=REGISTRY_BOT_HANDLE, created_at=NOW)
PARTY = DirectoryAffiliation(
    "Q2000001",
    "Parti Exemple",
    ROLE_PARTY_MEMBER,
    start_date=date(2010, 1, 1),
    start_precision=DatePrecision.YEAR,
)
SEAT = DirectoryAffiliation("Q3000001", "membre de l'Assemblée Exemple", ROLE_POSITION)


def entry(qid: str = A, name: str = "Personne Exemple", **fields: object) -> RegistryPerson:
    data: dict[str, object] = {
        "qid": qid,
        "display_name": name,
        "in_mvp_scope": True,
    }
    return RegistryPerson.model_validate(data | fields)


def found(qid: str = A, **fields: Any) -> DirectoryPerson:
    person = DirectoryPerson(
        qid=qid,
        labels={"fr": "Personne Exemple", "en": "Example Person"},
        aliases=("P. Exemple", "exemple"),
        country_codes=("FR",),
        affiliations=(PARTY, SEAT),
        an_actor_refs=("PA12345" if qid == A else f"PA{qid.removeprefix('Q')}",),
    )
    return replace(person, **fields)


class FakeDirectory:
    def __init__(self, *persons: DirectoryPerson, error: Exception | None = None) -> None:
        self.persons = {person.qid: person for person in persons}
        self.asked: list[list[str]] = []
        self._error = error

    async def fetch(self, qids: Sequence[str]) -> Mapping[str, DirectoryPerson]:
        self.asked.append(list(qids))
        if self._error:
            raise self._error
        return {qid: self.persons[qid] for qid in qids if qid in self.persons}


class FakePersons:
    def __init__(self, store: "Store") -> None:
        self._store = store

    async def get_by_wikidata_qid(self, qid: str) -> Person | None:
        self._store.events.append(f"read {qid}")
        return self._store.pending_persons.get(qid) or self._store.persons.get(qid)

    async def get_by_an_actor_ref(self, an_actor_ref: str) -> Person | None:
        self._store.events.append(f"read {an_actor_ref}")
        found = {**self._store.persons, **self._store.pending_persons}.values()
        return next((each for each in found if each.an_actor_ref == an_actor_ref), None)

    async def _write(self, kind: str, person: Person, context: ChangeContext) -> Person:
        assert person.wikidata_qid is not None
        self._store.pending_persons[person.wikidata_qid] = person
        self._store.pending_writes.append((kind, person, context))
        return person

    async def add(self, person: Person, context: ChangeContext) -> Person:
        return await self._write("add", person, context)

    async def update(self, person: Person, context: ChangeContext) -> Person:
        return await self._write("update", person, context)


class FakeContributions:
    def __init__(self, store: "Store") -> None:
        self._store = store

    async def add(self, contribution: Contribution) -> Contribution:
        self._store.pending_contributions.append(contribution)
        return contribution


class FakeUsers:
    def __init__(self, bot: AppUser | None) -> None:
        self._bot = bot

    async def get_by_handle(self, handle: str) -> AppUser | None:
        return self._bot if self._bot and self._bot.handle == handle else None


class Store:
    """What is committed, and what the open transaction has written so far."""

    def __init__(self) -> None:
        self.persons: dict[str, Person] = {}
        self.writes: list[tuple[str, Person, ChangeContext]] = []
        self.contributions: list[Contribution] = []
        self.rollbacks = 0
        self.events: list[str] = []  # the locks held and the persons read, in order
        self.discard()

    def discard(self) -> None:
        self.pending_persons: dict[str, Person] = {}
        self.pending_writes: list[tuple[str, Person, ChangeContext]] = []
        self.pending_contributions: list[Contribution] = []


class FakeLocks:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def hold(self, keys: Sequence[str]) -> None:
        self.store.events.extend(f"lock {key}" for key in keys)


class FakeUnitOfWork:
    def __init__(self, store: Store, *, bot: AppUser | None = BOT) -> None:
        self.store = store
        self._bot = bot

    async def __aenter__(self) -> Self:
        self.store.discard()
        self.persons = FakePersons(self.store)
        self.contributions = FakeContributions(self.store)
        self.users = FakeUsers(self._bot)
        self.locks = FakeLocks(self.store)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self.store.discard()

    async def commit(self) -> None:
        self.store.persons.update(self.store.pending_persons)
        self.store.writes.extend(self.store.pending_writes)
        self.store.contributions.extend(self.store.pending_contributions)
        self.store.discard()

    async def rollback(self) -> None:
        self.store.rollbacks += 1
        self.store.discard()


async def sync(
    store: Store,
    entries: Sequence[RegistryPerson],
    directory: FakeDirectory,
    *,
    dry_run: bool = False,
    bot: AppUser | None = BOT,
) -> SyncReport:
    return await sync_registry(
        entries,
        directory=directory,
        uow=FakeUnitOfWork(store, bot=bot),  # type: ignore[arg-type]  # in-memory stand-in
        now=lambda: NOW,
        dry_run=dry_run,
    )


def actions(report: SyncReport) -> list[SyncAction]:
    return [result.action for result in report.results]


async def test_first_sync_creates_the_person_from_registry_and_directory() -> None:
    store = Store()

    report = await sync(store, [entry()], FakeDirectory(found()))

    assert actions(report) == [SyncAction.CREATED]
    person = store.persons[A]
    assert person.display_name == "Personne Exemple"
    assert person.kind is PersonKind.POLITICIAN
    assert person.layer is DataLayer.CURATED
    assert person.status is PersonStatus.ACTIVE
    assert person.created_by == BOT.id
    assert person.is_in_mvp_scope is True
    assert person.public_figure_basis == "wikidata"
    assert person.an_actor_ref == "PA12345"
    assert person.country_codes == ("FR",)
    # The display name itself is not repeated among the other names.
    assert person.search_aliases == ("Example Person", "exemple", "P. Exemple")
    # Nothing from the directory may be used to decide who is speaking.
    assert person.match_aliases == ()
    assert person.attribution_names() == ("Personne Exemple",)
    assert set(person.affiliations) == {
        PersonAffiliation(
            org_label="Parti Exemple",
            org_wikidata_qid="Q2000001",
            role="member",
            start_date=date(2010, 1, 1),
            start_precision=DatePrecision.YEAR,
            source="wikidata",
        ),
        PersonAffiliation(
            org_label="membre de l'Assemblée Exemple",
            org_wikidata_qid="Q3000001",
            role="position",
            source="wikidata",
        ),
    }
    assert report.results[0].affiliations == 2
    assert report.results[0].affiliations_added == 2


async def test_a_created_person_is_a_published_contribution_of_the_registry_bot() -> None:
    store = Store()

    await sync(store, [entry()], FakeDirectory(found()))

    (contribution,) = store.contributions
    ((kind, person, context),) = store.writes
    assert kind == "add"
    assert contribution.kind is ContributionKind.ADD_PERSON
    assert contribution.contributor_id == BOT.id
    assert contribution.status is ContributionStatus.PUBLISHED
    assert contribution.decided_at == NOW
    assert contribution.decision_reason
    assert contribution.target_id is None
    assert contribution.payload["wikidata_qid"] == A
    assert context.author_id == BOT.id
    assert context.contribution_id == contribution.id
    assert context.reason == "registry sync: new person from the curated registry"
    assert person == store.persons[A]


async def test_a_second_sync_writes_nothing() -> None:
    store = Store()
    directory = FakeDirectory(found(), found(B))
    entries = [entry(), entry(B, "Autre Exemple")]
    await sync(store, entries, directory)
    writes, contributions = list(store.writes), list(store.contributions)

    report = await sync(store, entries, directory)

    assert actions(report) == [SyncAction.UNCHANGED, SyncAction.UNCHANGED]
    assert store.writes == writes
    assert store.contributions == contributions
    assert report.results[0].affiliations == 2
    assert report.results[0].affiliations_added == 0


async def test_a_change_in_the_directory_updates_the_person() -> None:
    store = Store()
    await sync(store, [entry()], FakeDirectory(found()))
    created = store.persons[A]
    new_party = DirectoryAffiliation("Q2000009", "Nouveau Parti", ROLE_PARTY_MEMBER)

    report = await sync(
        store, [entry()], FakeDirectory(found(affiliations=(SEAT, new_party), aliases=()))
    )

    (result,) = report.results
    assert result.action is SyncAction.UPDATED
    assert result.changed_fields == ("search_aliases", "affiliations")
    assert (result.affiliations_added, result.affiliations_removed) == (1, 1)
    updated = store.persons[A]
    assert updated.id == created.id
    assert updated.created_by == created.created_by
    assert {item.org_label for item in updated.affiliations} == {
        "Nouveau Parti",
        "membre de l'Assemblée Exemple",
    }
    kind, _, context = store.writes[-1]
    contribution = store.contributions[-1]
    assert kind == "update"
    assert context.reason == "registry sync: update (search_aliases, affiliations)"
    assert context.contribution_id == contribution.id
    assert (contribution.target_type, contribution.target_id) == ("person", created.id)
    assert contribution.payload["changed_fields"] == ["search_aliases", "affiliations"]


async def test_a_change_in_the_registry_updates_the_person() -> None:
    store = Store()
    await sync(store, [entry()], FakeDirectory(found()))

    report = await sync(
        store, [entry(name="Personne Renommée", in_mvp_scope=False)], FakeDirectory(found())
    )

    assert report.results[0].changed_fields == (
        "display_name",
        "search_aliases",
        "is_in_mvp_scope",
    )
    assert store.persons[A].display_name == "Personne Renommée"
    # The former display name is still a name the directory knows.
    assert "Personne Exemple" in store.persons[A].search_aliases


async def test_registry_overrides_complete_the_directory() -> None:
    store = Store()
    overrides = {
        "match_aliases": ["Exemple (P.)", "Personne Exemple"],
        "affiliations": [{"org_label": "Collectif Exemple", "start_date": "2024-02-01"}],
    }

    await sync(
        store,
        [entry(country_codes=["FR", "BE"], overrides=overrides)],
        FakeDirectory(found(country_codes=("FR", "CH"))),
    )

    person = store.persons[A]
    assert person.country_codes == ("BE", "CH", "FR")
    # The curated alias is kept apart from the names of the directory; the display name
    # is not repeated.
    assert person.match_aliases == ("Exemple (P.)",)
    assert "Exemple (P.)" not in person.search_aliases
    assert person.attribution_names() == ("Personne Exemple", "Exemple (P.)")
    # A date typed in the registry is an exact day unless the entry says otherwise.
    assert (
        PersonAffiliation(
            org_label="Collectif Exemple",
            start_date=date(2024, 2, 1),
            start_precision=DatePrecision.DAY,
            source="registry",
        )
        in person.affiliations
    )
    assert len(person.affiliations) == 3


# ADR-0034 point 15: the checked accounts come from persons.yaml only; the accounts of Wikidata
# are kept apart, without the ones the maintainer excluded. Invented handles.
async def test_x_accounts_come_from_the_registry_and_wikidata_without_the_excluded() -> None:
    store = Store()
    overrides = {"x_accounts": ["compte_fictif"], "x_accounts_excluded": ["Homonyme_1"]}
    wikidata = ("homonyme_1", "Compte_Fictif", "ancien_compte")

    created = await sync(
        store, [entry(overrides=overrides)], FakeDirectory(found(x_accounts=wikidata))
    )
    person = store.persons[A]
    changed = await sync(
        store,
        [entry(overrides=overrides | {"x_accounts": ["Compte_Bis", "compte_fictif"]})],
        FakeDirectory(found(x_accounts=("Compte_Fictif",))),
    )

    assert person.x_accounts == ("compte_fictif",)
    assert person.x_accounts_wikidata == ("ancien_compte", "Compte_Fictif")
    (first,) = created.results
    assert (first.x_accounts.added, first.x_accounts.removed) == (("compte_fictif",), ())
    assert first.x_accounts_wikidata.added == ("ancien_compte", "Compte_Fictif")
    (second,) = changed.results
    assert second.changed_fields == ("x_accounts", "x_accounts_wikidata")
    assert (second.x_accounts.added, second.x_accounts.removed) == (("Compte_Bis",), ())
    assert (second.x_accounts_wikidata.added, second.x_accounts_wikidata.removed) == (
        (),
        ("ancien_compte",),
    )
    assert store.persons[A].x_accounts == ("Compte_Bis", "compte_fictif")


async def test_a_registry_date_can_be_marked_as_known_to_the_year_only() -> None:
    store = Store()
    affiliation = {
        "org_label": "Collectif Exemple",
        "start_date": "2024-02-01",
        "start_precision": "year",
    }

    await sync(store, [entry(overrides={"affiliations": [affiliation]})], FakeDirectory(found()))

    (manual,) = [item for item in store.persons[A].affiliations if item.source == "registry"]
    assert (manual.start_date, manual.start_precision) == (date(2024, 1, 1), DatePrecision.YEAR)
    assert manual.start_display() == "2024"


async def test_a_change_of_precision_alone_is_a_change() -> None:
    store = Store()
    await sync(store, [entry()], FakeDirectory(found()))
    exact = replace(PARTY, start_precision=DatePrecision.DAY)

    report = await sync(store, [entry()], FakeDirectory(found(affiliations=(exact, SEAT))))

    assert report.results[0].action is SyncAction.UPDATED
    assert report.results[0].changed_fields == ("affiliations",)


@pytest.mark.parametrize("refs", [(), ("PA111", "PA222")])
async def test_assembly_reference_is_left_empty_unless_there_is_exactly_one(
    refs: tuple[str, ...],
) -> None:
    store = Store()

    await sync(store, [entry()], FakeDirectory(found(an_actor_refs=refs)))

    assert store.persons[A].an_actor_ref is None


async def test_fields_the_sync_does_not_own_are_kept() -> None:
    store = Store()
    await sync(store, [entry()], FakeDirectory(found()))
    other_author = uuid7()
    store.persons[A] = replace(
        store.persons[A], languages=("fr", "en"), senat_ref="12345A", created_by=other_author
    )

    report = await sync(store, [entry()], FakeDirectory(found()))

    assert actions(report) == [SyncAction.UNCHANGED]
    assert store.persons[A].languages == ("fr", "en")
    assert store.persons[A].senat_ref == "12345A"
    assert store.persons[A].created_by == other_author


async def test_a_qid_missing_from_the_directory_is_reported_and_not_written() -> None:
    store = Store()

    report = await sync(store, [entry(), entry(B, "Autre Exemple")], FakeDirectory(found()))

    assert actions(report) == [SyncAction.CREATED, SyncAction.NOT_FOUND]
    assert report.count(SyncAction.NOT_FOUND) == 1
    assert set(store.persons) == {A}
    assert len(store.contributions) == 1


# ADR-0034 point 15 (review of part e): the checked accounts and aliases come from persons.yaml
# only: taking one out is written even when Wikidata no longer gives the person's item, with a
# revision, and the line says it; the rest of the person is left as it was.
async def test_an_account_taken_out_of_the_registry_is_removed_when_wikidata_has_no_item() -> None:
    store = Store()
    checked = {"x_accounts": ["compte_fictif"], "match_aliases": ["P. Exemple"]}
    await sync(store, [entry(overrides=checked)], FakeDirectory(found()))
    before = store.persons[A]

    report = await sync(store, [entry(overrides={"x_accounts": []})], FakeDirectory())

    (result,) = report.results
    assert result.action is SyncAction.NOT_FOUND
    assert result.changed_fields == ("match_aliases", "x_accounts")
    assert (result.x_accounts.added, result.x_accounts.removed) == ((), ("compte_fictif",))
    after = store.persons[A]
    assert (after.x_accounts, after.match_aliases) == ((), ())
    assert replace(after, x_accounts=(), match_aliases=()) == replace(
        before, x_accounts=(), match_aliases=()
    )
    assert len(store.contributions) == 2  # the update is traced like any other


async def test_dry_run_reports_the_changes_and_writes_nothing() -> None:
    store = Store()

    report = await sync(store, [entry()], FakeDirectory(found()), dry_run=True)

    assert report.dry_run is True
    assert actions(report) == [SyncAction.CREATED]
    assert report.results[0].affiliations_added == 2
    assert (store.persons, store.writes, store.contributions) == ({}, [], [])
    assert store.rollbacks == 1


async def test_the_directory_is_asked_once_for_all_the_entries() -> None:
    directory = FakeDirectory(found(), found(B))

    await sync(Store(), [entry(), entry(B, "Autre Exemple")], directory)

    assert directory.asked == [[A, B]]


# Reviews of S25b: before it reads a person, the sync holds the lock an acceptance holds (one
# waits for the other, then finds the person the other wrote), once for all its entries.
async def test_the_sync_holds_the_lock_of_person_writes_once_before_any_read() -> None:
    store = Store()

    await sync(store, [entry(B, "Autre Exemple"), entry()], FakeDirectory(found(), found(B)))

    assert store.events[0] == "lock person-writes"
    assert store.events.count("lock person-writes") == 1
    assert {f"read {A}", f"read {B}"} <= set(store.events[1:])


# Second review of S25b: one Assembly reference, one person. Two entries whose items carry the
# same reference (a duplicate in Wikidata) fail the sync, which names them; nothing is written.
async def test_two_entries_of_one_assembly_reference_fail_the_sync_and_write_nothing() -> None:
    store = Store()

    with pytest.raises(AssemblyReferenceTakenError, match=f"PA12345 of {B} is already held by {A}"):
        await sync(
            store,
            [entry(), entry(B, "Autre Exemple")],
            FakeDirectory(found(), found(B, an_actor_refs=("PA12345",))),
        )

    assert (store.persons, store.contributions) == ({}, [])


# Third review of S25b: Wikidata moves a reference from one listed item to another (a mistake
# corrected). Whatever the order of persons.yaml, the item that gives it up is written first,
# and the sync passes: one reference, one person, at every write.
async def test_a_reference_wikidata_moves_between_listed_items_moves_whatever_the_order() -> None:
    store = Store()
    await sync(store, [entry(), entry(B, "Autre Exemple")], FakeDirectory(found(), found(B)))
    moved = FakeDirectory(found(an_actor_refs=()), found(B, an_actor_refs=("PA12345",)))

    report = await sync(store, [entry(B, "Autre Exemple"), entry()], moved)

    assert [(result.qid, result.action) for result in report.results] == [
        (B, SyncAction.UPDATED),
        (A, SyncAction.UPDATED),
    ]
    assert (store.persons[A].an_actor_ref, store.persons[B].an_actor_ref) == (None, "PA12345")
    assert [person.wikidata_qid for _, person, _ in store.writes[-2:]] == [A, B]


# The same along a chain: C takes B's reference, which takes A's, which gives its up.
async def test_references_moved_along_a_chain_are_written_from_its_end() -> None:
    third = "Q1000003"
    store = Store()
    listed = [entry(), entry(B, "Autre Exemple"), entry(third, "Troisième Exemple")]
    await sync(store, listed, FakeDirectory(found(), found(B), found(third)))
    moved = FakeDirectory(
        found(an_actor_refs=()),
        found(B, an_actor_refs=("PA12345",)),
        found(third, an_actor_refs=("PA1000002",)),
    )

    await sync(store, list(reversed(listed)), moved)

    assert [person.wikidata_qid for _, person, _ in store.writes[-3:]] == [A, B, third]
    assert [store.persons[qid].an_actor_ref for qid in (A, B, third)] == [
        None,
        "PA12345",
        "PA1000002",
    ]


async def test_nothing_is_written_when_the_directory_cannot_be_read() -> None:
    store = Store()

    with pytest.raises(DirectoryError):
        await sync(store, [entry()], FakeDirectory(error=DirectoryError("unreachable")))

    assert (store.persons, store.contributions) == ({}, [])


async def test_the_registry_bot_must_exist() -> None:
    store = Store()

    with pytest.raises(NotFoundError, match="paroles admin seed"):
        await sync(store, [entry()], FakeDirectory(found()), bot=None)

    assert store.persons == {}
