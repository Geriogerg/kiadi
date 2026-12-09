# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored themes of passages (roadmap S14), as the application role.

Synthetic passages of a fictional sitting (``tests/fixtures/search``) and the synthetic
taxonomy of ``tests/fixtures/topics``.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.sources.registry_files import load_topics
from paroles.application.embed_passages import EmbedPassages
from paroles.domain.claims import LlmSystem
from paroles.domain.enums import LlmOutcome, LlmPurpose
from paroles.domain.errors import ConflictError
from paroles.domain.ids import PassageId, StatementId, uuid7
from paroles.domain.registry import RegistryTopic
from paroles.domain.segmentation import segment_statement
from paroles.domain.stance import LlmSpending, LlmUsage
from paroles.domain.topics import Taxonomy, TopicLabel, TopicMethod
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
MODEL = "test/hashing@1"
METHOD = TopicMethod(taxonomy_version=TAXONOMY.version, embedding_model=MODEL, threshold=0.3)
ARBITRATED = replace(
    METHOD, margin=0.05, arbiter=LlmSystem("scripted", "scripted-1", "topics_test@1")
)


async def _prepare(uow_factory: Any, *methods: TopicMethod) -> None:
    async with uow_factory() as uow:
        await uow.topics.sync(TAXONOMY)
        for method in methods:
            await uow.topics.record_method(method)
        await uow.commit()


async def _unlabelled(uow_factory: Any, method: TopicMethod = METHOD) -> list[Any]:
    async with uow_factory() as uow:
        return list(await uow.topics.unlabelled(method.version, MODEL, after=None, limit=1000))


async def _rows(session_factory: async_sessionmaker[AsyncSession], sql: str) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text(sql)))


async def test_sync_writes_the_taxonomy_and_keeps_topic_ids(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with uow_factory() as uow:
        first = await uow.topics.sync(TAXONOMY)
        await uow.commit()
    renamed = tuple(
        replace_label(topic, "Soins") if topic.slug == "sante" else topic
        for topic in TAXONOMY.topics
        if topic.slug != "energie"
    )
    added = RegistryTopic(slug="mer", label_fr="Mer", definition_fr="La pêche et les ports.")
    changed = Taxonomy((*renamed, added))

    async with uow_factory() as uow:
        second = await uow.topics.sync(changed)
        await uow.commit()

    assert set(first) == set(TAXONOMY.slugs)
    assert set(second) == set(changed.slugs)
    # A slug keeps its id: stored labels and the filters of stored searches still name it.
    assert all(second[slug] == first[slug] for slug in set(first) & set(second))
    stored = {
        row.slug: row
        for row in await _rows(
            session_factory, "SELECT slug, id, label_fr, definition_fr, taxonomy_version FROM topic"
        )
    }
    assert stored["sante"].label_fr == "Soins"
    assert stored["mer"].definition_fr == "La pêche et les ports."
    assert stored["mer"].taxonomy_version == changed.version
    # A theme left out of the file stays, with the version that last held it: labels may name it.
    assert stored["energie"].id == first["energie"]
    assert stored["energie"].taxonomy_version == TAXONOMY.version


def replace_label(topic: RegistryTopic, label: str) -> RegistryTopic:
    return topic.model_copy(update={"label_fr": label})


async def test_unlabelled_lists_public_passages_with_a_vector_the_method_has_not_seen(
    sitting: Any, uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _prepare(uow_factory, METHOD, ARBITRATED)
    everything = await _unlabelled(uow_factory)
    ids = [item.passage_id for item in everything]

    # Every passage of the sitting, by id, with its words and its stored vector.
    stored = await _rows(session_factory, "SELECT id, text FROM passage ORDER BY id")
    assert ids == [row.id for row in stored]
    assert everything[0].text == stored[0].text
    assert everything[0].vector == pytest.approx(
        sitting.embedder.embed_documents([stored[0].text])[0], abs=1e-3
    )
    async with uow_factory() as uow:
        page = await uow.topics.unlabelled(METHOD.version, MODEL, after=ids[1], limit=2)
        other_model = await uow.topics.unlabelled(METHOD.version, "other@1", after=None, limit=9)
    assert [item.passage_id for item in page] == ids[2:4]
    assert list(other_model) == []  # vectors of another model cannot be compared

    hidden, no_vector, labelled = ids[0], ids[1], ids[2]
    async with session_factory() as session:
        await session.execute(
            text(
                "UPDATE statement SET visibility = 'hidden_moderated' WHERE id ="
                " (SELECT statement_id FROM passage WHERE id = :id)"
            ),
            {"id": hidden},
        )
        await session.execute(
            text("UPDATE passage SET embedding = NULL, embedding_model = NULL WHERE id = :id"),
            {"id": no_vector},
        )
        await session.commit()
    async with uow_factory() as uow:
        await uow.topics.store(METHOD.version, {labelled: []})
        await uow.commit()

    left = {item.passage_id for item in await _unlabelled(uow_factory)}
    hidden_ones = {
        row.id
        for row in await _rows(
            session_factory, "SELECT id FROM passage WHERE visibility <> 'public'"
        )
    }
    assert hidden in hidden_ones
    assert left == set(ids) - hidden_ones - {no_vector, labelled}
    # Another method has seen none of them: the labelled passage is to do again.
    assert labelled in {item.passage_id for item in await _unlabelled(uow_factory, ARBITRATED)}


async def test_passages_of_a_person_who_is_not_active_are_left_alone(
    sitting: Any, uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _prepare(uow_factory, METHOD)
    person_b = sitting.persons["B"].id
    async with session_factory() as session:
        await session.execute(
            text("UPDATE person SET status = 'rejected' WHERE id = :id"), {"id": person_b}
        )
        await session.commit()

    left = {item.passage_id for item in await _unlabelled(uow_factory)}

    async with session_factory() as session:
        of_b = set(
            await session.scalars(
                text("SELECT id FROM passage WHERE person_id = :id"), {"id": person_b}
            )
        )
    assert of_b
    assert left
    assert not left & of_b  # their words are never sent to an arbiter


async def test_store_replaces_the_labels_of_a_passage_and_marks_it(
    sitting: Any, uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _prepare(uow_factory, METHOD, ARBITRATED)
    first, second, *_ = [item.passage_id for item in await _unlabelled(uow_factory)]
    gone = PassageId(uuid7())

    async with uow_factory() as uow:
        marked = await uow.topics.store(
            METHOD.version,
            {
                first: [TopicLabel("sante", 0.71), TopicLabel("ecole", 0.33)],
                second: [],  # examined, without a theme: marked all the same
                gone: [TopicLabel("sante", 0.5)],  # cut again meanwhile: skipped
            },
        )
        await uow.commit()

    labels = (
        "SELECT p.passage_id, t.slug, p.score, p.method_version, p.arbitrated"
        " FROM passage_topic p JOIN topic t ON t.id = p.topic_id ORDER BY t.slug"
    )
    assert marked == 2
    assert [tuple(row) for row in await _rows(session_factory, labels)] == [
        (first, "ecole", pytest.approx(0.33), METHOD.version, False),
        (first, "sante", pytest.approx(0.71), METHOD.version, False),
    ]
    marks = "SELECT id FROM passage WHERE topics_examined_by = '{}'"
    assert {row.id for row in await _rows(session_factory, marks.format(METHOD.version))} == {
        first,
        second,
    }

    async with uow_factory() as uow:
        await uow.topics.store(
            ARBITRATED.version, {first: [TopicLabel("banques", 0.52, arbitrated=True)]}
        )
        await uow.commit()

    # The labels of the old method are gone with it.
    assert [tuple(row) for row in await _rows(session_factory, labels)] == [
        (first, "banques", pytest.approx(0.52), ARBITRATED.version, True)
    ]
    assert {row.id for row in await _rows(session_factory, marks.format(ARBITRATED.version))} == {
        first
    }
    for version, slug in (("centroid-unknown", "sante"), (METHOD.version, "inconnu")):
        async with uow_factory() as uow:
            with pytest.raises(ConflictError):
                await uow.topics.store(version, {second: [TopicLabel(slug, 0.5)]})


async def test_a_method_is_recorded_once_with_what_shapes_it(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _prepare(uow_factory, METHOD, ARBITRATED, METHOD)

    rows = await _rows(
        session_factory,
        "SELECT version, taxonomy_version, embedding_model, threshold, margin, arbiter_engine,"
        " arbiter_engine_version, arbiter_prompt_version FROM topic_method ORDER BY margin",
    )

    assert [tuple(row) for row in rows] == [
        (METHOD.version, TAXONOMY.version, MODEL, 0.3, 0.0, None, None, None),
        (
            ARBITRATED.version,
            TAXONOMY.version,
            MODEL,
            0.3,
            0.05,
            "scripted",
            "scripted-1",
            "topics_test@1",
        ),
    ]


async def test_a_passage_cut_again_is_labelled_again(sitting: Any, uow_factory: Any) -> None:
    await _prepare(uow_factory, METHOD)
    before = await _unlabelled(uow_factory)
    async with uow_factory() as uow:
        await uow.topics.store(METHOD.version, {item.passage_id: [] for item in before})
        await uow.commit()
    assert await _unlabelled(uow_factory) == []

    # Correct one word of the long statement of A, and cut it again: one passage is replaced.
    async with uow_factory() as uow:
        long_one = max(
            [await uow.statements.get(StatementId(sid)) for sid in await _statement_ids(uow)],
            key=lambda statement: len(statement.text),
        )
        bot = await uow.users.get_by_handle("bot:exemple")
        corrected = await uow.statements.update(
            replace(long_one, text=long_one.text.replace("quinze", "vingt", 1)),
            ChangeContext(author_id=bot.id, reason="test"),
        )
        assert corrected.text != long_one.text
        await uow.passages.replace_for_statement(corrected.id, segment_statement(corrected))
        await uow.commit()
    await EmbedPassages(uow_factory, sitting.embedder).run()

    again = await _unlabelled(uow_factory)

    assert len(again) == 1  # the passages the new cut kept keep their mark
    assert again[0].passage_id not in {item.passage_id for item in before}
    assert "vingt" in again[0].text


async def _statement_ids(uow: Any) -> list[Any]:
    return [statement.id for statement in await uow.statements.list_public(after=None, limit=1000)]


async def test_the_ledger_accepts_the_topics_purpose(uow_factory: Any) -> None:
    spending = LlmSpending(
        purpose=LlmPurpose.TOPICS,
        engine="mistral",
        engine_version="mistral-small-2603",
        prompt_version="topics_v1@0123abcd",
        usage=LlmUsage(input_tokens=300, output_tokens=8, cost_eur=0.0001, attempts=1),
        outcome=LlmOutcome.OK,
    )

    async with uow_factory() as uow:
        await uow.llm_usage.add(spending)
        await uow.commit()

    assert LlmPurpose.TOPICS.value == "topics"
