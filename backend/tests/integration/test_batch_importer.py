# SPDX-License-Identifier: AGPL-3.0-or-later
"""A batch of entries beside its importer's own proposals (roadmap S37, ADR-0037): the
statements an acceptance publishes count in no daily limit, and the batch neither raises nor
lowers its importer's tier, which rates the proposals sent one by one. As the application
role; fictional persons, invented words."""

import pytest

from paroles.application.contributions import Contributions
from paroles.domain.contribution_entry import StatementProposal
from paroles.domain.enums import SourceKind
from paroles.domain.errors import RateLimitedError

from .test_batch_desk import FACTS, GROUND, Desk, an_entry, desk, page
from .test_review_contributions import review
from .test_verify_contributions import KNOWN, TYPED, article, received

__all__ = ["desk", "review"]  # the fixtures, used by name

pytestmark = pytest.mark.integration


# a65: the lines of a batch are not proposals of the day; neither is the batch, which has its
# own limit (ADR-0037).
async def test_the_children_of_a_batch_count_in_no_daily_limit(desk: Desk) -> None:
    await desk.accepted(3)
    contributions = Contributions(
        desk.site.uow, max_quote_chars=3000, limit=2, clock=desk.site.clock
    )
    proposal = StatementProposal(
        text=TYPED, language="fr", source_url=KNOWN, source_kind=SourceKind.PRESS_ARTICLE
    )

    for _ in range(2):
        await contributions.submit(
            await desk.importer(), person_id=desk.site.person.id, proposal=proposal
        )
    with pytest.raises(RateLimitedError):
        await contributions.submit(
            await desk.importer(), person_id=desk.site.person.id, proposal=proposal
        )


# a66: published, withdrawn, its sample contradicted, refused: the tier sees none of it.
async def test_a_batch_neither_raises_nor_lowers_its_importers_tier(desk: Desk) -> None:
    service = desk.service()
    contradicted = await desk.sampled(
        3, pages={2: received(page(2), article("Le canton fermera ses écoles."))}, sample_size=3
    )
    await service.accept(desk.moderator, contradicted, facts=FACTS, ground=GROUND)
    await service.withdraw(desk.moderator, contradicted, facts=FACTS, ground=GROUND)
    refused = await desk.sampled(entries={4: an_entry(4)})
    await service.refuse(desk.moderator, refused, facts=FACTS, ground=GROUND)

    async with desk.site.uow() as uow:
        record = await uow.contributions.record_of(await desk.importer())

    assert record.published_new == 0
    assert record.moderated_statements == 0
    assert (record.last_contradiction_at, record.last_refusal_at) == (None, None)
