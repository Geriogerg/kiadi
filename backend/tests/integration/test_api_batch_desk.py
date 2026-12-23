# SPDX-License-Identifier: AGPL-3.0-or-later
"""The desk of the batches of entries on the site (roadmap S37, ADR-0037): a moderator lists
the batches that wait, reads one (its sample and its entries) and decides it; the front page of
the desk counts them. As the application role, through the API; fictional persons, invented
words. The routes' guards (a moderator's session, the site's origin, no cache) are checked with
every other route of moderation (``test_api_moderation``)."""

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.application.contributions import Contributions
from paroles.application.moderate_statement import ModerateStatement
from paroles.domain.enums import ModerationActionKind, PersonStatus
from paroles.domain.ids import ContributionId, ModerationActionId
from paroles.ports.repositories import ChangeContext

from .test_api_moderation import (
    APPEALS,
    BATCHES,
    MODERATOR_HANDLE,
    NOBODY,
    QUEUE,
    Api,
    a_moderator,
    api,
    as_moderator,
    mailer,
    site,
)
from .test_appeals import WHY
from .test_batch_desk import FACTS, GROUND, Desk, an_entry, said
from .test_review_contributions import Review
from .test_statement_decisions import NOTIFIER, reported
from .test_verify_contributions import NAME, QID, Site

__all__ = ["api", "mailer", "site"]  # the fixtures, used by name

pytestmark = pytest.mark.integration

REASONS = {"facts": FACTS, "ground": GROUND}


@pytest.fixture
async def desk(site: Site) -> Desk:
    """The site's account made an importer (its moderator is the API's)."""
    return await Desk(Review(site)).open()


async def test_a_moderator_reads_and_decides_batches_on_the_site(
    api: Api,
    mailer: RecordingMailer,
    desk: Desk,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    site = desk.site
    first = await desk.sampled(3, sample_size=3)
    second = await desk.sampled(entries={4: an_entry(4)})
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        listed = await client.get(BATCHES)
        sheet = await client.get(f"{BATCHES}/{first}")
        entries = await client.get(f"{BATCHES}/{first}/entries", params={"limit": 2})
        rest = await client.get(
            f"{BATCHES}/{first}/entries", params={"after": entries.json()["next_after"]}
        )
        accepted = await client.post(f"{BATCHES}/{first}/approval", json=REASONS)
        again = await client.post(f"{BATCHES}/{first}/approval", json=REASONS)
        refused = await client.post(f"{BATCHES}/{second}/refusal", json=REASONS)
        withdrawn = await client.post(f"{BATCHES}/{first}/withdrawal", json=REASONS)
        restored = await client.post(f"{BATCHES}/{first}/restoration", json=REASONS)
        upheld = await client.post(f"{BATCHES}/{first}/upholding", json=REASONS)
        blank = await client.post(f"{BATCHES}/{second}/refusal", json={"facts": " ", "ground": "x"})
        unknown = await client.get(f"{BATCHES}/{NOBODY}")

    assert listed.status_code == 200, listed.text
    assert [
        (item["id"], item["importer_handle"], item["entries"], item["contradicted"])
        for item in listed.json()["items"]
    ] == [(str(first), site.account.handle, 3, 0), (str(second), site.account.handle, 1, 0)]
    assert listed.json()["next_cursor"] is None
    assert sheet.status_code == 200, sheet.text
    read = sheet.json()
    assert (read["status"], read["licence"], read["entries"], read["skipped"]) == (
        "awaiting_review",
        "cc-by-4.0",
        3,
        0,
    )
    assert [(line["line"], line["verdict"]) for line in read["sample"]] == [
        (1, "found"),
        (2, "found"),
        (3, "found"),
    ]
    assert read["sample"][0]["entry"]["text"] == said(1)
    assert {check["code"] for check in read["sample"][0]["checks"]} >= {"valid", "reachable"}
    assert (read["contradicted"], read["earlier"][0]["id"], read["appeal"]) == (
        False,
        str(second),
        None,
    )
    assert [line["line"] for line in entries.json()["lines"]] == [1, 2]
    assert ([line["line"] for line in rest.json()["lines"]], rest.json()["next_after"]) == (
        [3],
        None,
    )
    assert accepted.status_code == 200, accepted.text
    assert (accepted.json()["status"], accepted.json()["statements"]) == ("published", 3)
    assert again.status_code == 409
    assert (refused.status_code, refused.json()["status"]) == (200, "rejected")
    assert (withdrawn.json()["status"], withdrawn.json()["statements"]) == (
        "hidden_moderated",
        3,
    )
    assert (restored.json()["status"], restored.json()["statements"]) == ("published", 3)
    assert upheld.status_code == 409  # no appeal to answer
    assert blank.status_code == 422
    assert unknown.status_code == 404
    assert len(await desk.statements(first)) == 3


# S37-a60: the front page of the desk counts the batches that wait for a decision: sampled and
# undecided, reopened by an appeal of their refusal, or withdrawn with an appeal waiting.
async def test_the_queue_counts_the_batches_waiting_for_a_decision(
    api: Api,
    mailer: RecordingMailer,
    desk: Desk,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await desk.uploaded({9: an_entry(9)})  # its sample is not checked yet: not counted
    first = await desk.sampled(entries={1: an_entry(1)})
    second = await desk.sampled(entries={2: an_entry(2)})
    await a_moderator(session_factory)
    counts: list[Any] = []
    async with api() as client:
        await as_moderator(client, mailer)
        counts.append((await client.get(QUEUE)).json()["batches"])
        await client.post(f"{BATCHES}/{first}/approval", json=REASONS)
        await client.post(f"{BATCHES}/{second}/refusal", json=REASONS)
        counts.append((await client.get(QUEUE)).json()["batches"])
        withdrawn = await client.post(f"{BATCHES}/{first}/withdrawal", json=REASONS)
        counts.append((await client.get(QUEUE)).json()["batches"])
    await desk.appeal(first, ModerationActionId(UUID(withdrawn.json()["decision_id"])))
    await desk.appeal(second, (await desk.actions(second))[-1].id)
    async with api() as client:
        await as_moderator(client, mailer)
        counts.append((await client.get(QUEUE)).json()["batches"])

    assert counts == [2, 0, 0, 2]


# Review of S37a: a withdrawal closes the open reports on the batch's statements, so its reasons
# never name a notifier: the site says so in its fixed word, as the desk of the reports does.
async def test_a_withdrawal_whose_reasons_name_a_notifier_is_refused_in_a_fixed_word(
    api: Api,
    mailer: RecordingMailer,
    desk: Desk,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    batch_id = await desk.sampled(2, sample_size=2)
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        await client.post(f"{BATCHES}/{batch_id}/approval", json=REASONS)
        first, *_ = await desk.statements(batch_id)
        await reported(desk.review, first.id, name=NOTIFIER)
        withdrawn = await client.post(
            f"{BATCHES}/{batch_id}/withdrawal",
            json={"facts": f"Signalé par {NOTIFIER}.", "ground": GROUND},
        )

    assert (withdrawn.status_code, withdrawn.json()["errors"][0]["type"]) == (
        422,
        "names_a_notifier",
    )
    assert (await desk.statements(batch_id))[0].visibility == "public"


# Review of S37a: the answer to the appeal of a line hidden on its own is not a restore while its
# batch stays withdrawn; the site says why, in a fixed word, and the appeal stays open.
async def test_an_appeal_of_a_line_is_not_answered_by_a_restore_while_its_batch_is_withdrawn(
    api: Api,
    mailer: RecordingMailer,
    desk: Desk,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    site = desk.site
    batch_id = await desk.sampled(2, sample_size=2)
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        accepted = await client.post(f"{BATCHES}/{batch_id}/approval", json=REASONS)
        assert accepted.status_code == 200, accepted.text
        first, *_ = await desk.statements(batch_id)
        await ModerateStatement(site.uow).run(
            first.id,
            ModerationActionKind.HIDE,
            facts=FACTS,
            ground=GROUND,
            moderator_handle=MODERATOR_HANDLE,
        )
        [hide] = await site.rows(
            "SELECT id FROM moderation_action WHERE target_id = :id", id=first.id
        )
        [child] = await site.rows(
            "SELECT contribution_id FROM statement WHERE id = :id", id=first.id
        )
        site.clock.advance(hours=1)
        await Contributions(site.uow, max_quote_chars=3000, clock=site.clock).appeal(
            await desk.importer(),
            ContributionId(child.contribution_id),
            decision_id=ModerationActionId(hide.id),
            explanation=WHY,
        )
        withdrawn = await client.post(f"{BATCHES}/{batch_id}/withdrawal", json=REASONS)
        assert withdrawn.status_code == 200, withdrawn.text
        [appeal] = await site.rows(
            "SELECT id FROM appeal WHERE contribution_id = :id", id=child.contribution_id
        )
        reversed_ = await client.post(
            f"{APPEALS}/{appeal.id}/decision", json={"answer": "reverse", **REASONS}
        )
        read = await client.get(f"{APPEALS}/{appeal.id}")

    assert (reversed_.status_code, reversed_.json()["errors"][0]["type"]) == (
        409,
        "batch_withdrawn",
    )
    assert reversed_.json()["existing_id"] == str(batch_id)  # the batch to restore first
    assert read.json()["status"] == "open"
    assert (await desk.statements(batch_id))[0].visibility == "hidden_moderated"


# Review of S37a: the sheet and the pages of entries name the person each line gives the words
# to, as the desk of a held contribution does: a wrong person is the error a batch must show.
# A line whose person the site no longer presents says so (its acceptance leaves it out).
async def test_each_line_names_the_person_it_gives_the_words_to(
    api: Api,
    mailer: RecordingMailer,
    desk: Desk,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    site = desk.site
    gone = await site.add_person("Dominique Fictive", "Q999999902")
    batch = await desk.sampled(
        entries={1: an_entry(1), 2: an_entry(2, qid="Q999999902")}, sample_size=2
    )
    async with site.uow() as uow:
        await uow.persons.update(
            replace(gone, status=PersonStatus.REJECTED),
            ChangeContext(author_id=site.account.id, reason="test"),
        )
        await uow.commit()
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        sheet = await client.get(f"{BATCHES}/{batch}")
        entries = await client.get(f"{BATCHES}/{batch}/entries")

    assert sheet.status_code == 200, sheet.text
    named = {"wikidata_qid": QID, "id": str(site.person.id), "name": NAME}
    left_out = {"wikidata_qid": "Q999999902", "id": None, "name": None}
    assert {line["line"]: line["person"] for line in sheet.json()["sample"]} == {
        1: named,
        2: left_out,
    }
    assert [line["person"] for line in entries.json()["lines"]] == [named, left_out]
