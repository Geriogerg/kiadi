# SPDX-License-Identifier: AGPL-3.0-or-later
"""Labelling every passage with its themes (roadmap S14), as the application role.

The fictional sitting of ``tests/fixtures/search``, the synthetic taxonomy of
``tests/fixtures/topics``, the hashing embedder and a scripted arbiter: no model, nothing paid.
"""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.sources.registry_files import load_topics
from paroles.application.assign_topics import AssignTopics
from paroles.application.label_topics import LabelTopics
from paroles.cli import topics as topics_cli
from paroles.cli.main import app as cli
from paroles.domain.errors import ConflictError
from paroles.domain.stance import LlmUsage
from paroles.domain.topics import Taxonomy

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parents[1] / "fixtures" / "topics"
TAXONOMY = Taxonomy(load_topics(FIXTURES / "topics.yaml"))
THRESHOLD = 0.3
LABELS = (
    "SELECT t.slug, p.text, pt.arbitrated FROM passage_topic pt"
    " JOIN passage p ON p.id = pt.passage_id JOIN topic t ON t.id = pt.topic_id"
)


def _labelling(embedder: Any, arbiter: Any = None, *, margin: float = 0.0) -> LabelTopics:
    assigner = CentroidTopicAssigner(embedder, TAXONOMY, threshold=THRESHOLD, margin=margin)
    return LabelTopics(assigner, arbiter)


async def _scalar(session_factory: async_sessionmaker[AsyncSession], sql: str) -> Any:
    async with session_factory() as session:
        return await session.scalar(text(sql))


async def _labels(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text(LABELS)))


async def test_assign_labels_every_passage_once_and_resumes(
    sitting: Any, uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    passages = await _scalar(session_factory, "SELECT count(*) FROM passage")
    assign = AssignTopics(uow_factory, _labelling(sitting.embedder), batch_size=50)

    report = await assign.run()
    again = await assign.run()

    labels = await _labels(session_factory)
    assert (report.passages, again.passages) == (passages, 0)
    assert report.method_version == assign.method.version
    assert (report.labels, report.labelled) == (len(labels), len({row.text for row in labels}))
    assert 0 < report.labelled < passages  # most of the sitting is about none of the six themes
    assert (report.arbitrated, report.cost_eur, report.stopped_by_budget) == (0, 0.0, False)
    # The passage about the retirement age has that theme, and not the one about banks.
    pensions = {row.slug for row in labels if row.text.startswith("Mes chers collègues, l'âge")}
    banks = {row.slug for row in labels if "frais bancaires sont devenus" in row.text}
    assert "retraites" in pensions
    assert "banques" not in pensions
    assert "banques" in banks
    # Every passage is marked, the taxonomy and the method are stored.
    assert (
        await _scalar(
            session_factory, "SELECT count(*) FROM passage WHERE topics_examined_by IS NULL"
        )
        == 0
    )
    assert await _scalar(session_factory, "SELECT count(*) FROM topic") == len(TAXONOMY.topics)
    assert await _scalar(session_factory, "SELECT version FROM topic_method") == (
        report.method_version
    )


async def test_assign_refuses_an_embedder_that_is_not_the_model_of_the_index(
    sitting: Any,
    uow_factory: Any,
    hashing_embedder: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    other = hashing_embedder(model_id="test/other@1")

    with pytest.raises(ConflictError, match="test/hashing@1"):
        await AssignTopics(uow_factory, _labelling(other)).run()

    assert await _scalar(session_factory, "SELECT count(*) FROM topic") == 0
    assert await _scalar(session_factory, "SELECT count(*) FROM passage_topic") == 0


async def test_arbitration_stops_at_its_budget_and_is_in_the_ledger(
    sitting: Any,
    uow_factory: Any,
    scripted_arbiter: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    passages = await _scalar(session_factory, "SELECT count(*) FROM passage")
    usage = LlmUsage(input_tokens=300, output_tokens=8, cost_eur=0.001, attempts=1)
    arbiter = scripted_arbiter(usage=usage)  # keeps none of the themes it is offered
    # A margin so wide that many passages have a theme too close to call.
    labelling = _labelling(sitting.embedder, arbiter, margin=0.25)

    stopped = await AssignTopics(uow_factory, labelling, batch_size=50, budget_eur=0.0025).run()

    # 0.001 € a call: the third call passes the budget, the fourth is never made.
    assert (stopped.arbitrated, stopped.stopped_by_budget) == (3, True)
    assert stopped.cost_eur == pytest.approx(0.003)
    assert len(arbiter.calls) == 3
    assert 0 < stopped.passages < passages  # the rest waits for the next run
    ledger = "SELECT purpose, engine, engine_version, prompt_version, outcome FROM llm_usage"
    async with session_factory() as session:
        rows = [tuple(row) for row in await session.execute(text(ledger))]
    assert rows == [("topics", "scripted", "scripted-1", "topics_test@1", "ok")] * 3

    done = await AssignTopics(uow_factory, labelling, batch_size=50, budget_eur=10).run()

    assert (stopped.passages + done.passages, done.stopped_by_budget) == (passages, False)
    assert done.arbitrated == len(arbiter.calls) - 3 > 0
    assert await _scalar(session_factory, "SELECT count(*) FROM llm_usage") == len(arbiter.calls)
    # The arbiter kept nothing: no label is arbitrated, and none is under the sure bound.
    assert not any(row.arbitrated for row in await _labels(session_factory))
    assert await _scalar(session_factory, "SELECT min(score) FROM passage_topic") >= 0.55 - 1e-6


@pytest.fixture
def use_embedder(migrated_url: str, app_url: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Point the command at the test database; make it load ``embedder``."""
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)

    def use(embedder: Any) -> None:
        monkeypatch.setattr(topics_cli, "load_embedder", lambda *_, **__: embedder)

    return use


async def invoke(*args: str) -> Result:
    return await asyncio.to_thread(CliRunner().invoke, cli, list(args))


async def test_topics_assign_prints_what_it_did(
    sitting: Any, use_embedder: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    use_embedder(sitting.embedder)
    passages = await _scalar(session_factory, "SELECT count(*) FROM passage")

    first = await invoke("topics", "assign", "--dir", str(FIXTURES), "--threshold", "0.3")
    again = await invoke("topics", "assign", "--dir", str(FIXTURES), "--threshold", "0.3")

    assert first.exit_code == 0, first.output
    labelled = await _scalar(
        session_factory, "SELECT count(DISTINCT passage_id) FROM passage_topic"
    )
    labels = await _scalar(session_factory, "SELECT count(*) FROM passage_topic")
    version = await _scalar(session_factory, "SELECT version FROM topic_method")
    assert (
        f"method {version}: 6 topics (taxonomy {TAXONOMY.version}), threshold 0.3" in first.output
    )
    assert "test/hashing@1" in first.output
    assert f"{passages} passages examined, {labelled} with a theme, {labels} labels" in first.output
    assert "0 passages examined" in again.output


async def test_topics_assign_says_what_is_missing(
    sitting: Any, use_embedder: Any, tmp_path: Path
) -> None:
    use_embedder(sitting.embedder)

    no_file = await invoke("topics", "assign", "--dir", str(tmp_path))
    no_budget = await invoke("topics", "assign", "--dir", str(FIXTURES), "--arbitrate")
    no_key = await invoke(
        "topics", "assign", "--dir", str(FIXTURES), "--arbitrate", "--budget-eur", "1"
    )

    assert no_file.exit_code == 1
    assert "topics.yaml: file not found" in no_file.output
    assert no_budget.exit_code == 1
    assert "--budget-eur" in no_budget.output  # an arbiter is paid: say how much at most
    assert no_key.exit_code == 1
    assert "PAROLES_MISTRAL_API_KEY" in no_key.output
