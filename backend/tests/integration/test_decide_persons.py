# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the persons contributors propose (roadmap S25, ADR-0036).

Accepted, a person is written like one of the registry's, in the community layer and on a
moderator's decision: found by the search box, shown, and named by a contribution at once.
Refused, nothing is written about them. The Wikidata item is read before the decision, outside
its transaction. As the application role; fictional persons and made-up items only (a fake
directory), never a real one's.
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.decide_persons import ACCEPTED, REFUSED, DecidePersons
from paroles.application.find_persons import FindPersons
from paroles.application.notify_decisions import DecisionNotifier
from paroles.application.registry import SyncAction, sync_registry
from paroles.application.seed import seed_bot_users
from paroles.domain.accounts import TERMS_VERSION, email_lookup_hash
from paroles.domain.contribution_entry import StatementProposal
from paroles.domain.entities import AppUser, Person, PersonAffiliation
from paroles.domain.enums import (
    ContributionStatus,
    DataLayer,
    ModerationActionKind,
    PersonKind,
    PersonStatus,
    SourceKind,
    UserKind,
)
from paroles.domain.errors import (
    AccountGoneError,
    AssemblyReferenceTakenError,
    ChangedSincePreviewError,
    DirectoryError,
    InvalidCursorError,
    KnownPersonError,
    ModerationRefusedError,
    NotFoundError,
    PersonNotAcceptableError,
    PersonRefusal,
)
from paroles.domain.ids import ContributionId, PersonId, UserId, uuid7
from paroles.domain.person_proposal import PersonProposal
from paroles.domain.registry import PersonOverrides, RegistryPerson
from paroles.ports.person_directory import (
    ROLE_PARTY_MEMBER,
    DirectoryAffiliation,
    DirectoryPerson,
)
from paroles.ports.repositories import ChangeContext, UnitOfWork

from .conftest import AUTH_SECRET, PII_KEY, paused, waiting_for_the_account

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 20, 9, tzinfo=UTC)
QID = "Q987654301"  # made-up items: the fake directory knows them, Wikidata is never asked
OTHER_QID = "Q987654302"
AN_REF = "PA999001"  # a made-up reference of the Assembly
PARTY_QID = "Q987654390"
PAGE = "https://www.mairie-exemple.fr/le-conseil/la-maire"
ROLE = "Maire de Village-Exemple depuis 2020."
FACTS = "La maire de Village-Exemple, élue en 2020 : sa page sur le site de la mairie."
GROUND = "Personnalité publique : un mandat électif en cours (règles de contribution)."
REFUSED_FACTS = "Rien ne montre une fonction publique : la page citée est un blog personnel."
REFUSED_GROUND = "Seules les personnalités publiques sont ajoutées (règles de contribution)."


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def item(
    qid: str = QID,
    *,
    human: bool = True,
    labels: Mapping[str, str] | None = None,
    an_actor_refs: tuple[str, ...] = (),
) -> DirectoryPerson:
    """A made-up Wikidata item of a fictional person."""
    return DirectoryPerson(
        qid=qid,
        labels={"en": "Paule Example", "fr": "Paule Exemple"} if labels is None else labels,
        aliases=("P. Exemple",),
        country_codes=("FR",),
        affiliations=(DirectoryAffiliation(PARTY_QID, "Parti Exemple", ROLE_PARTY_MEMBER),),
        an_actor_refs=an_actor_refs,
        x_accounts=("paule_exemple",),
        is_human=human,
    )


class FakeDirectory:
    """Wikidata as the tests want it: the items it holds, or an error."""

    def __init__(self, *items: DirectoryPerson, error: Exception | None = None) -> None:
        self.items = {each.qid: each for each in items}
        self.error = error
        self.asked: list[tuple[str, ...]] = []

    async def fetch(self, qids: Sequence[str]) -> Mapping[str, DirectoryPerson]:
        self.asked.append(tuple(qids))
        if self.error is not None:
            raise self.error
        return {qid: self.items[qid] for qid in qids if qid in self.items}


class Desk:
    """A moderator, a contributor who proposes persons, and the decisions on them."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory
        self.clock = Clock()
        self.moderator = AppUser(
            id=UserId(uuid7()),
            kind=UserKind.ADMIN,
            handle="modo-exemple",
            created_at=NOW,
            roles=("moderator",),
        )
        self.contributor = AppUser(
            id=UserId(uuid7()), kind=UserKind.HUMAN, handle="camille-exemple", created_at=NOW
        )

    def uow(self) -> UnitOfWork:
        return SqlUnitOfWork(self.session_factory)

    async def open(self) -> "Desk":
        await seed_bot_users(self.uow(), lambda: NOW)
        async with self.uow() as uow:
            await uow.users.add(self.moderator)
            await uow.users.add(self.contributor)
            await uow.terms.accept(self.contributor.id, TERMS_VERSION, at=NOW)
            await uow.commit()
        return self

    def contributions(self) -> Contributions:
        return Contributions(self.uow, max_quote_chars=1000, clock=self.clock)

    def service(
        self,
        directory: FakeDirectory | None = None,
        *,
        uow_factory: Callable[[], UnitOfWork] | None = None,
        **named: Any,
    ) -> DecidePersons:
        return DecidePersons(
            self.uow if uow_factory is None else uow_factory,
            directory=FakeDirectory(item()) if directory is None else directory,
            clock=self.clock,
            **named,
        )

    async def proposed(
        self, qid: str | None = QID, *, name: str = "Paule Exemple", account: AppUser | None = None
    ) -> ContributionId:
        """A person proposed by the contributor (or ``account``)."""
        view = await self.contributions().propose_person(
            self.contributor if account is None else account,
            PersonProposal(name=name, public_role=ROLE, source_url=PAGE, wikidata_qid=qid),
        )
        self.clock.advance(minutes=1)
        return view.contribution.id

    async def rows(self, query: str, **values: Any) -> list[Any]:
        async with self.session_factory() as session:
            return list((await session.execute(text(query), values)).all())


@pytest.fixture
async def desk(session_factory: async_sessionmaker[AsyncSession]) -> Desk:
    return await Desk(session_factory).open()


# S25-b4 (AC4): an accepted person is written at once, as Wikidata gives them, under the name the
# moderator chose among its labels: found by the search box (by that name and by Wikidata's
# other names), shown, and named by a contribution. Its first version points to the proposal;
# the decision keeps both reasons. No checked alias nor account on X: persons.yaml keeps those.
async def test_an_accepted_person_becomes_findable_searchable_and_contributable(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()

    decided = await desk.service().accept(
        desk.moderator,
        proposal,
        qid=QID,
        display_name="Paule Exemple",
        kind=PersonKind.POLITICIAN,
        an_actor_ref=None,
        facts=FACTS,
        ground=GROUND,
    )

    assert decided.contribution.status is ContributionStatus.PUBLISHED
    assert decided.person_id is not None
    expected = Person(
        id=decided.person_id,
        display_name="Paule Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.COMMUNITY,
        wikidata_qid=QID,
        status=PersonStatus.ACTIVE,
        search_aliases=("P. Exemple", "Paule Example"),
        x_accounts_wikidata=("paule_exemple",),  # Wikidata's: shown, never trusted
        country_codes=("FR",),
        created_by=desk.contributor.id,
        public_figure_basis="moderator_decision",
        affiliations=(
            PersonAffiliation(
                org_label="Parti Exemple",
                org_wikidata_qid=PARTY_QID,
                role=ROLE_PARTY_MEMBER,
                source="wikidata",
            ),
        ),
    )
    finder = FindPersons(desk.uow)
    assert await finder.get(decided.person_id) == expected
    assert [found.id for found in await finder.search("paule exemple")] == [expected.id]
    assert [found.id for found in await finder.search("Paule Example")] == [expected.id]
    view = await desk.contributions().submit(
        desk.contributor,
        person_id=PersonId(expected.id),
        proposal=StatementProposal(
            text="Nous ouvrirons une école de plus à la rentrée.",
            language="fr",
            source_url="https://journal-fictif.fr/village-exemple/ecole",
            source_kind=SourceKind.PRESS_ARTICLE,
        ),
    )
    assert view.person == expected
    assert await desk.rows(
        "SELECT revision, author_id, contribution_id, reason FROM revision"
        " WHERE entity_type = 'person' AND entity_id = :id",
        id=expected.id,
    ) == [(1, desk.moderator.id, proposal, ACCEPTED)]
    assert await desk.rows(
        "SELECT status, decided_at, decision_reason FROM contribution WHERE id = :id", id=proposal
    ) == [("published", NOW + timedelta(minutes=1), ACCEPTED)]
    assert await desk.rows(
        "SELECT target_type, target_id, action, facts_and_circumstances, legal_or_policy_ground,"
        " decided_by, sent_to_author, attestations FROM moderation_action"
    ) == [
        ("contribution", proposal, "approve", FACTS, GROUND, desk.moderator.id, True, []),
    ]
    assert await desk.rows(
        "SELECT action, actor_id, target_id, details FROM audit_event"
        " WHERE action IN ('contribution.published', 'moderation.approve') ORDER BY action"
    ) == [
        (
            "contribution.published",
            desk.moderator.id,
            proposal,
            {"from": "submitted", "to": "published"},
        ),
        (
            "moderation.approve",
            desk.moderator.id,
            proposal,
            {"action_id": str(decided.action.id)},
        ),
    ]


# S25-b5 (AC4): a refused person is written nowhere, so never found; the proposal keeps the
# decision and its reasons. Wikidata is not even asked. The same item may be proposed again.
async def test_a_refused_person_is_never_findable_and_writes_no_person(desk: Desk) -> None:
    proposal = await desk.proposed()
    directory = FakeDirectory(item())

    decided = await desk.service(directory).reject(
        desk.moderator, proposal, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )

    assert decided.contribution.status is ContributionStatus.REJECTED
    assert decided.person_id is None
    assert directory.asked == []
    assert (
        await desk.rows(
            "SELECT id FROM person WHERE wikidata_qid = :qid OR display_name = 'Paule Exemple'",
            qid=QID,
        )
        == []
    )
    assert await desk.rows("SELECT entity_id FROM revision WHERE entity_type = 'person'") == []
    assert await FindPersons(desk.uow).search("Paule") == []
    assert await desk.rows(
        "SELECT status, decided_at, decision_reason FROM contribution WHERE id = :id", id=proposal
    ) == [("rejected", NOW + timedelta(minutes=1), REFUSED)]
    assert await desk.rows(
        "SELECT target_type, target_id, action, facts_and_circumstances, legal_or_policy_ground,"
        " decided_by, sent_to_author FROM moderation_action"
    ) == [
        (
            "contribution",
            proposal,
            "reject",
            REFUSED_FACTS,
            REFUSED_GROUND,
            desk.moderator.id,
            True,
        ),
    ]
    assert await desk.rows(
        "SELECT action, details FROM audit_event"
        " WHERE action IN ('contribution.rejected', 'moderation.reject') ORDER BY action"
    ) == [
        ("contribution.rejected", {"from": "submitted", "to": "rejected"}),
        ("moderation.reject", {"action_id": str(decided.action.id)}),
    ]
    again = await desk.proposed()
    assert again != proposal


# S25-b6: a person is accepted only on the item of a human being (Wikidata P31 Q5), and only
# under one of its labels: a name typed by hand, an alias, a namesake's item or a place never
# becomes a name the checks attribute words by. Nothing is written; the proposal still waits.
@pytest.mark.parametrize(
    ("found", "name", "refusal"),
    [
        (item(), "Paule Exemplaire", PersonRefusal.NOT_A_LABEL),  # typed, not a label
        (item(), "P. Exemple", PersonRefusal.NOT_A_LABEL),  # an alias: search only
        (item(), "paule exemple", PersonRefusal.NOT_A_LABEL),  # a label is taken as written
        (item(human=False), "Paule Exemple", PersonRefusal.NOT_A_HUMAN),
        (item(OTHER_QID), "Paule Exemple", PersonRefusal.NOT_IN_WIKIDATA),  # no such item
    ],
)
async def test_the_display_name_must_be_a_wikidata_label_of_a_human_item(
    desk: Desk, found: DirectoryPerson, name: str, refusal: PersonRefusal
) -> None:
    proposal = await desk.proposed()

    with pytest.raises(PersonNotAcceptableError) as refused:
        await desk.service(FakeDirectory(found)).accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name=name,
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )

    assert refused.value.code is refusal
    assert await desk.rows("SELECT id FROM person") == []
    assert await desk.rows("SELECT id FROM moderation_action") == []
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=proposal) == [
        ("submitted",)
    ]


async def a_person(
    desk: Desk, qid: str, *, status: PersonStatus, name: str, an_actor_ref: str | None = None
) -> Person:
    """A person of the item ``qid``, as the registry (active) or an earlier decision left it."""
    person = Person(
        id=PersonId(uuid7()),
        display_name=name,
        kind=PersonKind.OTHER,
        layer=DataLayer.CURATED if status is PersonStatus.ACTIVE else DataLayer.COMMUNITY,
        wikidata_qid=qid,
        status=status,
        an_actor_ref=an_actor_ref,
    )
    async with desk.uow() as uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        await uow.persons.add(person, ChangeContext(author_id=registry.id, reason="test"))
        await uow.commit()
    return person


# S25-b7: an item that is already a person of the site is answered with that person (its ID):
# nothing is written, the proposal still waits (a moderator refuses it, saying so). A row left
# proposed or refused under the item is the one an acceptance writes: one item, one person.
async def test_a_qid_already_active_is_answered_with_its_id_and_a_proposed_or_rejected_row_reused(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()
    # The registry adds the person while the proposal waits.
    known = await a_person(desk, QID, status=PersonStatus.ACTIVE, name="Paule Exemple")

    with pytest.raises(KnownPersonError) as raised:
        await desk.service().accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )

    assert raised.value.person_id == known.id
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=proposal) == [
        ("submitted",)
    ]
    assert await desk.rows("SELECT id FROM moderation_action") == []

    left = await a_person(desk, OTHER_QID, status=PersonStatus.REJECTED, name="Paule Ex.")
    other = await desk.proposed(OTHER_QID)
    decided = await desk.service(FakeDirectory(item(OTHER_QID))).accept(
        desk.moderator,
        other,
        qid=OTHER_QID,
        display_name="Paule Example",
        kind=PersonKind.POLITICIAN,
        an_actor_ref=None,
        facts=FACTS,
        ground=GROUND,
    )

    assert decided.person_id == left.id
    person = await FindPersons(desk.uow).get(left.id)
    assert person is not None
    assert (person.display_name, person.status, person.layer, person.public_figure_basis) == (
        "Paule Example",
        PersonStatus.ACTIVE,
        DataLayer.COMMUNITY,
        "moderator_decision",
    )
    assert await desk.rows(
        "SELECT revision, author_id, contribution_id, reason FROM revision"
        " WHERE entity_type = 'person' AND entity_id = :id ORDER BY revision",
        id=left.id,
    ) == [
        (
            1,
            (await desk.rows("SELECT id FROM app_user WHERE handle = 'bot:registry'"))[0][0],
            None,
            "test",
        ),
        (2, desk.moderator.id, other, ACCEPTED),
    ]


# S25-b8: Wikidata out of reach, nothing is read nor written: the moderator tries again later.
async def test_a_directory_failure_writes_nothing(desk: Desk) -> None:
    proposal = await desk.proposed()
    service = desk.service(FakeDirectory(error=DirectoryError("Wikidata could not be reached")))

    with pytest.raises(DirectoryError):
        await service.preview(desk.moderator, proposal, qid=QID)
    with pytest.raises(DirectoryError):
        await service.accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )

    assert await desk.rows("SELECT id FROM person") == []
    assert await desk.rows("SELECT id FROM moderation_action") == []
    assert await desk.rows("SELECT action FROM audit_event WHERE action LIKE 'moderation.%'") == []
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=proposal) == [
        ("submitted",)
    ]


# S25: before accepting, the moderator reads the item as an acceptance would (whether it is a
# human's, its labels to choose the name from, its other names, citizenship and parties) and
# the person of the site who already holds it, if any. Nothing is stored.
async def test_a_preview_shows_the_item_and_the_person_who_already_holds_it(desk: Desk) -> None:
    proposal = await desk.proposed()
    service = desk.service(FakeDirectory(item(), item(OTHER_QID, human=False)))

    preview = await service.preview(desk.moderator, proposal, qid=QID)
    known = await a_person(desk, OTHER_QID, status=PersonStatus.ACTIVE, name="Lieu Exemple")
    other = await service.preview(desk.moderator, proposal, qid=OTHER_QID)
    missing = await service.preview(desk.moderator, proposal, qid="Q987654303")

    assert (preview.qid, preview.item, preview.known) == (QID, item(), None)
    assert (other.item, other.known) == (item(OTHER_QID, human=False), known)
    assert (missing.item, missing.known) == (None, None)
    assert await desk.rows("SELECT id FROM moderation_action") == []
    with pytest.raises(ModerationRefusedError):
        await service.preview(desk.contributor, proposal, qid=QID)
    with pytest.raises(NotFoundError):
        await service.preview(desk.moderator, ContributionId(uuid7()), qid=QID)


# S25-b9: the registry sync writes only the persons persons.yaml lists: an accepted person it
# does not list is left as the moderator wrote them. Once listed (with names and accounts a
# maintainer checked), the same row is adopted: the same ID, curated now, its first author kept.
async def test_registry_sync_leaves_an_accepted_person_and_adopts_it_when_listed(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()
    decided = await desk.service().accept(
        desk.moderator,
        proposal,
        qid=QID,
        display_name="Paule Exemple",
        kind=PersonKind.POLITICIAN,
        an_actor_ref=None,
        facts=FACTS,
        ground=GROUND,
    )
    accepted = await FindPersons(desk.uow).get(PersonId(decided.person_id or uuid7()))
    directory = FakeDirectory(item(), item(OTHER_QID, labels={"fr": "Dominique Exemple"}))
    other = RegistryPerson(qid=OTHER_QID, display_name="Dominique Exemple", in_mvp_scope=False)
    listed = RegistryPerson(
        qid=QID,
        display_name="Paule Exemple",
        in_mvp_scope=True,
        overrides=PersonOverrides(
            match_aliases=("Paule Exemple-Martin",), x_accounts=("paule_exemple",)
        ),
    )

    left = await sync_registry([other], directory=directory, uow=desk.uow(), now=desk.clock)

    assert [result.qid for result in left.results] == [OTHER_QID]
    assert await FindPersons(desk.uow).get(PersonId(decided.person_id or uuid7())) == accepted

    adopted = await sync_registry(
        [other, listed], directory=directory, uow=desk.uow(), now=desk.clock
    )

    assert [(result.qid, result.action) for result in adopted.results] == [
        (OTHER_QID, SyncAction.UNCHANGED),
        (QID, SyncAction.UPDATED),
    ]
    person = await FindPersons(desk.uow).get(PersonId(decided.person_id or uuid7()))
    assert accepted is not None
    assert person == replace(
        accepted,
        layer=DataLayer.CURATED,
        public_figure_basis="wikidata",
        is_in_mvp_scope=True,
        match_aliases=("Paule Exemple-Martin",),
        x_accounts=("paule_exemple",),
    )
    assert [
        (row.revision, row.handle)
        for row in await desk.rows(
            "SELECT revision, handle FROM revision JOIN app_user ON app_user.id = author_id"
            " WHERE entity_type = 'person' AND entity_id = :id ORDER BY revision",
            id=accepted.id,
        )
    ] == [(1, desk.moderator.handle), (2, "bot:registry")]


ADDRESS = "camille@example.org"
SITE_URL = "https://paroles.example"


# S25-b10 (AC1): each decision on a proposed person is mailed to its contributor once committed,
# in words about a person: an acceptance links to the person's page. Then it is marked as told.
async def test_a_person_decision_is_notified(desk: Desk) -> None:
    async with desk.uow() as uow:
        await uow.users.set_address(
            desk.contributor.id,
            email_hash=email_lookup_hash(ADDRESS, key=AUTH_SECRET),
            email_encrypted=FernetCipher(PII_KEY).encrypt(ADDRESS),
        )
        await uow.commit()
    mailer = RecordingMailer()
    logged: list[tuple[str, dict[str, Any]]] = []
    service = desk.service(
        FakeDirectory(item()),
        notifier=DecisionNotifier(
            desk.uow, FernetCipher(PII_KEY), mailer, site_url=SITE_URL, clock=desk.clock
        ),
        log=lambda event, **fields: logged.append((event, fields)),
    )
    first = await desk.proposed()
    second = await desk.proposed(OTHER_QID, name="Dominique Exemple")

    accepted = await service.accept(
        desk.moderator,
        first,
        qid=QID,
        display_name="Paule Exemple",
        kind=PersonKind.POLITICIAN,
        an_actor_ref=None,
        facts=FACTS,
        ground=GROUND,
    )
    refused = await service.reject(
        desk.moderator, second, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )

    told, other = mailer.sent
    assert (told.to, other.to) == (ADDRESS, ADDRESS)
    assert told.subject == f"Décision de modération (référence {accepted.action.id})"
    assert "Décision : la personne que vous avez proposée est ajoutée au site." in told.body
    assert f"\n{SITE_URL}/personne/{accepted.person_id}\n" in told.body
    assert f"{SITE_URL}/compte/contributions/{first}\n" in told.body
    assert (FACTS in told.body, GROUND in told.body) == (True, True)
    assert "votre contribution est publiée" not in told.body
    assert other.subject == f"Décision de modération (référence {refused.action.id})"
    assert "Décision : la personne que vous avez proposée n'est pas ajoutée au site." in other.body
    assert "/personne/" not in other.body
    assert (REFUSED_FACTS in other.body, REFUSED_GROUND in other.body) == (True, True)
    assert await desk.rows("SELECT notified_at FROM moderation_action") == [
        (desk.clock(),),
        (desk.clock(),),
    ]
    assert logged == [
        (
            "moderation_decided",
            {"action": "approve", "contribution": str(first), "decision": str(accepted.action.id)},
        ),
        (
            "moderation_decided",
            {"action": "reject", "contribution": str(second), "decision": str(refused.action.id)},
        ),
    ]


# S25: the persons that persons' accounts propose wait in their own list, oldest first, page by
# page (a registry's record never waits). A moderator reads each with what it proposes, who sent
# it, the person of the site who already holds its item (added since), and the decisions taken.
async def test_the_proposed_persons_are_listed_by_age_and_each_read_with_its_decisions(
    desk: Desk,
) -> None:
    first = await desk.proposed()
    second = await desk.proposed(None, name="Dominique Exemple")
    third = await desk.proposed(OTHER_QID, name="Lieu Exemple")
    known = await a_person(desk, OTHER_QID, status=PersonStatus.ACTIVE, name="Lieu Exemple")
    refused = await desk.proposed("Q987654304", name="Claude Exemple")
    withdrawn = await desk.proposed("Q987654305", name="Sacha Exemple")
    await desk.contributions().withdraw(desk.contributor, withdrawn)
    registry = RegistryPerson(qid="Q987654306", display_name="Paule Example", in_mvp_scope=False)
    await sync_registry(
        [registry],
        directory=FakeDirectory(item("Q987654306")),
        uow=desk.uow(),
        now=desk.clock,
    )
    service = desk.service()
    decision = await service.reject(
        desk.moderator, refused, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )

    page = await service.queue(desk.moderator, cursor=None, limit=2)
    rest = await service.queue(desk.moderator, cursor=page.next_cursor, limit=2)
    read = await service.item(desk.moderator, refused)

    assert [each.contribution.id for each in page.items] == [first, second]
    assert [each.contribution.id for each in rest.items] == [third]
    assert rest.next_cursor is None
    head = page.items[0]
    assert head.proposal == PersonProposal(
        name="Paule Exemple", public_role=ROLE, source_url=PAGE, wikidata_qid=QID
    )
    assert (head.contributor_handle, head.account_deleted, head.known) == (
        "camille-exemple",
        False,
        None,
    )
    assert page.items[1].proposal.wikidata_qid is None
    assert rest.items[0].known == known
    assert read.contribution.status is ContributionStatus.REJECTED
    assert [(each.id, each.action) for each in read.decisions] == [
        (decision.action.id, ModerationActionKind.REJECT)
    ]
    with pytest.raises(ModerationRefusedError):
        await service.queue(desk.contributor, cursor=None)
    with pytest.raises(ModerationRefusedError):
        await service.item(desk.contributor, first)
    with pytest.raises(InvalidCursorError):
        await service.queue(desk.moderator, cursor="pas-un-curseur")


# S25 (the lock rule, ADR-0033): a decision on a proposed person holds the account first, then
# the proposal. A deletion of the account waits for an acceptance, which wins; an acceptance
# that waits for a deletion finds the account gone. None deadlocks.
async def test_a_person_decision_and_the_deletion_of_the_account_wait_for_each_other(
    desk: Desk,
) -> None:
    first = await desk.proposed()
    other = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle="dominique-exemple", created_at=NOW
    )
    async with desk.uow() as uow:
        await uow.users.add(other)
        await uow.terms.accept(other.id, TERMS_VERSION, at=NOW)
        await uow.commit()
    second = await desk.proposed(OTHER_QID, name="Dominique Exemple", account=other)

    def accepting(uow_factory: Callable[[], UnitOfWork], proposal: ContributionId, qid: str) -> Any:
        return desk.service(FakeDirectory(item(), item(OTHER_QID)), uow_factory=uow_factory).accept(
            desk.moderator,
            proposal,
            qid=qid,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )

    # An acceptance holds the account: the deletion waits; the acceptance wins.
    held_uow, reached, go = paused(desk.session_factory)
    accepted = asyncio.create_task(accepting(held_uow, first, QID))
    await reached.wait()
    deleting = asyncio.create_task(
        DeleteAccount(desk.uow, secret="secret-des-tests", clock=desk.clock).run(
            desk.contributor.id, by=desk.contributor.id
        )
    )
    await waiting_for_the_account(desk.session_factory, 1, lock="FOR UPDATE")
    go.set()
    done = await asyncio.wait_for(
        asyncio.gather(accepted, deleting, return_exceptions=True), timeout=30
    )
    assert not any(isinstance(each, BaseException) for each in done), done
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=first) == [
        ("published",)
    ]

    # A deletion holds the account: the acceptance waits, then finds the account gone.
    deleting_uow, reached, go = paused(desk.session_factory)
    deleting = asyncio.create_task(
        DeleteAccount(deleting_uow, secret="secret-des-tests", clock=desk.clock).run(
            other.id, by=other.id
        )
    )
    await reached.wait()
    late = asyncio.create_task(accepting(desk.uow, second, OTHER_QID))
    await waiting_for_the_account(desk.session_factory, 1)
    go.set()
    deleted, refused = await asyncio.wait_for(
        asyncio.gather(deleting, late, return_exceptions=True), timeout=30
    )
    assert not isinstance(deleted, BaseException), deleted
    assert isinstance(refused, AccountGoneError), refused
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=second) == [
        ("withdrawn",)
    ]
    assert await desk.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=OTHER_QID) == []


async def waiting_on_a_lock(desk: Desk) -> None:
    """Return once a session waits for a lock (a row, a key, an advisory lock); fail after 10 s."""
    waiting: list[Any] = []
    async with asyncio.timeout(10):
        while not waiting:
            await asyncio.sleep(0.02)
            waiting = await desk.rows(
                "SELECT 1 FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )


# Review of S25b: two proposals of one new item, accepted at the same moment by two moderators
# (or twice by one). The second waits for the first, then is told the person is on the site,
# with their ID, as for any known item: never a bare conflict of the database.
async def test_two_acceptances_of_one_item_at_once_answer_the_second_with_the_person(
    desk: Desk,
) -> None:
    first = await desk.proposed()
    other = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle="dominique-exemple", created_at=NOW
    )
    async with desk.uow() as uow:
        await uow.users.add(other)
        await uow.terms.accept(other.id, TERMS_VERSION, at=NOW)
        await uow.commit()
    second = await desk.proposed(account=other)

    def accepting(uow_factory: Callable[[], UnitOfWork], proposal: ContributionId) -> Any:
        return desk.service(uow_factory=uow_factory).accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )

    held_uow, reached, go = paused(desk.session_factory)
    winning = asyncio.create_task(accepting(held_uow, first))
    await reached.wait()  # the person is written, not yet committed
    late = asyncio.create_task(accepting(desk.uow, second))
    await waiting_on_a_lock(desk)
    go.set()
    won, lost = await asyncio.wait_for(
        asyncio.gather(winning, late, return_exceptions=True), timeout=30
    )

    assert not isinstance(won, BaseException), won
    assert isinstance(lost, KnownPersonError), lost
    assert lost.person_id == won.person_id
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=second) == [
        ("submitted",)
    ]


# Review of S25b: the registry lists an item while a moderator accepts it. The sync waits for
# the acceptance, then adopts the person it wrote (one item, one person): never a conflict of
# the database that fails the whole sync.
async def test_a_registry_sync_waits_for_an_acceptance_of_its_item_then_adopts_the_person(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()
    listed = RegistryPerson(qid=QID, display_name="Paule Exemple", in_mvp_scope=True)
    held_uow, reached, go = paused(desk.session_factory)
    accepting = asyncio.create_task(
        desk.service(uow_factory=held_uow).accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )
    )
    await reached.wait()  # the person is written, not yet committed
    syncing = asyncio.create_task(
        sync_registry([listed], directory=FakeDirectory(item()), uow=desk.uow(), now=desk.clock)
    )
    await waiting_on_a_lock(desk)
    go.set()
    accepted, synced = await asyncio.wait_for(
        asyncio.gather(accepting, syncing, return_exceptions=True), timeout=30
    )

    assert not isinstance(accepted, BaseException), accepted
    assert not isinstance(synced, BaseException), synced
    assert [(result.qid, result.action) for result in synced.results] == [(QID, SyncAction.UPDATED)]
    assert await desk.rows("SELECT id, layer FROM person WHERE wikidata_qid = :qid", qid=QID) == [
        (accepted.person_id, "curated")
    ]


async def other_account(desk: Desk) -> AppUser:
    """A second contributor, who has accepted the CGU."""
    other = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle="dominique-exemple", created_at=NOW
    )
    async with desk.uow() as uow:
        await uow.users.add(other)
        await uow.terms.accept(other.id, TERMS_VERSION, at=NOW)
        await uow.commit()
    return other


# Third review of S25b: the reference an acceptance keeps is the one its moderator read. When
# Wikidata changed it since (added, removed, another one), nothing is written: read it again.
async def test_an_acceptance_of_a_reference_wikidata_changed_since_it_was_read_writes_nothing(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()

    with pytest.raises(ChangedSincePreviewError):
        await desk.service(FakeDirectory(item(an_actor_refs=(AN_REF,)))).accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=None,
            facts=FACTS,
            ground=GROUND,
        )

    assert await desk.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=QID) == []
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=proposal) == [
        ("submitted",)
    ]


# Second review of S25b: two items that carry one Assembly reference (a duplicate in Wikidata),
# accepted at the same moment. The second waits for the first, then is told the reference is
# the first person's: never a conflict of the database.
async def test_two_items_of_one_assembly_reference_accepted_at_once_answer_the_second_with_it(
    desk: Desk,
) -> None:
    first = await desk.proposed()
    second = await desk.proposed(
        OTHER_QID, name="Dominique Exemple", account=await other_account(desk)
    )
    directory = FakeDirectory(
        item(an_actor_refs=(AN_REF,)),
        item(OTHER_QID, labels={"fr": "Dominique Exemple"}, an_actor_refs=(AN_REF,)),
    )

    def accepting(
        uow_factory: Callable[[], UnitOfWork], proposal: ContributionId, qid: str, name: str
    ) -> Any:
        return desk.service(directory, uow_factory=uow_factory).accept(
            desk.moderator,
            proposal,
            qid=qid,
            display_name=name,
            kind=PersonKind.POLITICIAN,
            an_actor_ref=AN_REF,
            facts=FACTS,
            ground=GROUND,
        )

    held_uow, reached, go = paused(desk.session_factory)
    winning = asyncio.create_task(accepting(held_uow, first, QID, "Paule Exemple"))
    await reached.wait()  # the person is written, not yet committed
    late = asyncio.create_task(accepting(desk.uow, second, OTHER_QID, "Dominique Exemple"))
    await waiting_on_a_lock(desk)
    go.set()
    won, lost = await asyncio.wait_for(
        asyncio.gather(winning, late, return_exceptions=True), timeout=30
    )

    assert not isinstance(won, BaseException), won
    assert isinstance(lost, AssemblyReferenceTakenError), lost
    assert lost.person_id == won.person_id
    assert await desk.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=OTHER_QID) == []
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=second) == [
        ("submitted",)
    ]


# Second review of S25b: persons.yaml lists an item whose Assembly reference an accepted person
# of another item already holds. The sync fails whole, saying which items and which reference,
# and writes nothing: the maintainer decides which item is the person's.
async def test_a_registry_entry_whose_assembly_reference_is_taken_fails_the_sync_saying_so(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()
    await desk.service(FakeDirectory(item(an_actor_refs=(AN_REF,)))).accept(
        desk.moderator,
        proposal,
        qid=QID,
        display_name="Paule Exemple",
        kind=PersonKind.POLITICIAN,
        an_actor_ref=AN_REF,
        facts=FACTS,
        ground=GROUND,
    )
    listed = RegistryPerson(qid=OTHER_QID, display_name="Dominique Exemple", in_mvp_scope=True)
    directory = FakeDirectory(
        item(OTHER_QID, labels={"fr": "Dominique Exemple"}, an_actor_refs=(AN_REF,))
    )

    with pytest.raises(AssemblyReferenceTakenError) as raised:
        await sync_registry([listed], directory=directory, uow=desk.uow(), now=desk.clock)

    assert {OTHER_QID, QID, AN_REF} <= set(str(raised.value).replace(",", " ").split())
    assert await desk.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=OTHER_QID) == []


# Review of S25b: an item whose Assembly reference (P4123) is already another person's is not
# written (one reference, one person): the moderator is told who holds it, nothing is written,
# the proposal still waits. Never a bare conflict of the database.
async def test_an_item_whose_assembly_reference_is_another_persons_is_answered_with_that_person(
    desk: Desk,
) -> None:
    holder = await a_person(
        desk, OTHER_QID, status=PersonStatus.ACTIVE, name="Dominique Exemple", an_actor_ref=AN_REF
    )
    proposal = await desk.proposed()

    with pytest.raises(AssemblyReferenceTakenError) as raised:
        await desk.service(FakeDirectory(item(an_actor_refs=(AN_REF,)))).accept(
            desk.moderator,
            proposal,
            qid=QID,
            display_name="Paule Exemple",
            kind=PersonKind.POLITICIAN,
            an_actor_ref=AN_REF,
            facts=FACTS,
            ground=GROUND,
        )

    assert raised.value.person_id == holder.id
    assert await desk.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=QID) == []
    assert await desk.rows("SELECT status FROM contribution WHERE id = :id", id=proposal) == [
        ("submitted",)
    ]
