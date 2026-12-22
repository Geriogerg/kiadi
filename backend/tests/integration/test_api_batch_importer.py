# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an importer sees of a batch of entries on the site (roadmap S37, ADR-0037): the batch
is one line of their contributions, followed on its own page, never with its sample; they
withdraw it while it waits; a statement it published that moderation hid is contested from the
page its mail names; their export holds it, never its sample. Through the API, as the
application role; fictional persons, invented words."""

import json
from typing import Any

import pytest
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.application.notify_decisions import DecisionNotifier
from paroles.domain.ids import ContributionId

from .conftest import PII_KEY, signed_up
from .test_api_moderation import Api, api, mailer, site
from .test_appeals import SITE_URL, WHY
from .test_batch_desk import FACTS, GROUND, Desk, an_entry, page, said
from .test_review_contributions import Review
from .test_statement_decisions import decide
from .test_verify_contributions import Site, article, received

__all__ = ["api", "mailer", "site"]  # the fixtures, used by name

pytestmark = pytest.mark.integration

PATH = "/v1/contributions"
IMPORTER = "sacha-lot"
CONTRADICTED = "Le canton fermera ses écoles."  # what the page of line 2 says instead


@pytest.fixture
async def desk(site: Site) -> Desk:
    return Desk(await Review(site).open())


async def importing(client: Any, mailer: RecordingMailer, desk: Desk) -> None:
    """Sign up on the site and take the importer's role: the desk's batches are theirs."""
    await signed_up(client, mailer, email="sacha.lot@example.org", handle=IMPORTER)
    async with desk.site.uow() as uow:
        account = await uow.users.get_by_handle(IMPORTER)
    assert account is not None
    await desk.open(account.id)


async def contradicted_batch(desk: Desk) -> ContributionId:
    """Four lines, all sampled; the page of line 2 says other words."""
    return await desk.sampled(4, pages={2: received(page(2), article(CONTRADICTED))}, sample_size=4)


# a62: the batch is one line, its page tells what was kept and published, never the sample.
async def test_the_importer_follows_a_batch_but_never_learns_its_sample(
    api: Api, mailer: RecordingMailer, desk: Desk
) -> None:
    async with api() as client:
        await importing(client, mailer, desk)
        batch_id = await contradicted_batch(desk)
        waiting = await client.get(PATH)
        await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
        listed = await client.get(PATH)
        read = await client.get(f"{PATH}/{batch_id}")

    assert waiting.status_code == 200, waiting.text
    [item] = waiting.json()["items"]
    assert set(item) == {
        "id",
        "kind",
        "version",
        "status",
        "created_at",
        "decided_at",
        "licence",
        "entries",
        "skipped",
        "published",
        "decision",
        "appeal",
    }
    assert (item["kind"], item["status"], item["licence"]) == (
        "import_batch",
        "awaiting_review",
        "cc-by-4.0",
    )
    assert (item["entries"], item["skipped"], item["published"]) == (4, [], None)
    # Its children are not lines of the list: the batch is.
    assert [(each["id"], each["status"]) for each in listed.json()["items"]] == [
        (str(batch_id), "published")
    ]
    assert read.status_code == 200, read.text
    body = read.json()
    assert (body["published"], body["decision"]["action"]) == (3, "approve")
    assert (body["decision"]["ground"], body["appeal"]) == (GROUND, None)
    # Nothing of what its sample found: neither the lines drawn nor their checks.
    for answer in (waiting, listed, read):
        assert "text_match" not in answer.text
        assert "sample" not in answer.text


# a63: withdrawn while it is sampled or waits for a moderator; not once decided.
async def test_the_importer_withdraws_a_batch_while_it_waits(
    api: Api, mailer: RecordingMailer, desk: Desk
) -> None:
    async with api() as client:
        await importing(client, mailer, desk)
        sampled = await desk.uploaded({1: an_entry(1)})
        waiting = await desk.sampled(2)
        accepted = await desk.accepted(2)
        first = await client.post(f"{PATH}/{sampled}/withdrawal")
        second = await client.post(f"{PATH}/{waiting}/withdrawal")
        refused = await client.post(f"{PATH}/{accepted}/withdrawal")

    assert first.status_code == 200, first.text
    assert (first.json()["kind"], first.json()["status"]) == ("import_batch", "withdrawn")
    assert (second.json()["status"], second.json()["entries"]) == ("withdrawn", 2)
    assert refused.status_code == 409, refused.text
    assert [
        (await desk.site.contribution(each)).status for each in (sampled, waiting, accepted)
    ] == ["withdrawn", "withdrawn", "published"]


# a64: the mail of a hidden statement names its own page, which links its batch.
async def test_a_hidden_statement_of_a_batch_is_contested_from_the_page_its_mail_names(
    api: Api, mailer: RecordingMailer, desk: Desk
) -> None:
    async with api() as client:
        await importing(client, mailer, desk)
        batch_id = await desk.accepted(2)
        [hidden, _] = await desk.statements(batch_id)
        decision = await decide(desk.review, hidden.id)
        told = RecordingMailer()
        await DecisionNotifier(
            desk.site.uow, FernetCipher(PII_KEY), told, site_url=SITE_URL, clock=desk.site.clock
        ).notify(decision.id)
        [child] = await desk.site.rows(
            "SELECT contribution_id FROM statement WHERE id = :id", id=hidden.id
        )
        read = await client.get(f"{PATH}/{child.contribution_id}")
        appealed = await client.post(
            f"{PATH}/{child.contribution_id}/appeal",
            json={"decision_id": str(decision.id), "explanation": WHY},
        )

    [mail] = told.sent
    assert f"{SITE_URL}/compte/contributions/{child.contribution_id}" in mail.body
    assert read.status_code == 200, read.text
    body = read.json()
    assert (body["kind"], body["batch_id"], body["text"]) == (
        "add_statement",
        str(batch_id),
        said(1),
    )
    assert (body["decision"]["action"], body["statement_id"]) == ("hide", None)
    assert body["decision"]["appealable_until"] is not None
    assert appealed.status_code == 200, appealed.text
    assert appealed.json()["appeal"]["status"] == "open"


# a67: the export holds the batch and the decisions on it, never its sample.
async def test_the_export_holds_the_batch_and_its_decisions_never_its_sample(
    api: Api, mailer: RecordingMailer, desk: Desk
) -> None:
    async with api() as client:
        await importing(client, mailer, desk)
        batch_id = await contradicted_batch(desk)
        decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
        exported = (await client.post("/v1/account/export")).json()

    [batch] = [each for each in exported["contributions"] if each["kind"] == "import_batch"]
    assert batch["id"] == str(batch_id)
    assert batch["payload"]["licence"] == "cc-by-4.0"
    assert [line["line"] for line in batch["payload"]["entries"]] == [1, 2, 3, 4]
    assert batch["checks"] == []
    children = [each for each in exported["contributions"] if each["batch_id"] == str(batch_id)]
    assert len(children) == 3
    assert [(each["id"], each["action"]) for each in exported["decisions"]] == [
        (str(decided.action.id), "approve")
    ]
    assert CONTRADICTED not in json.dumps(exported)
    assert "seed" not in json.dumps(exported)
