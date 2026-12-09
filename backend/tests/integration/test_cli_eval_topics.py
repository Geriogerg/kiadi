# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval topics-sample` (roadmap S14): the passages to annotate, from the database.

The fictional sitting of ``tests/fixtures/search`` and the synthetic taxonomy of
``tests/fixtures/topics``.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.eval_files import read_jsonl
from paroles.cli.main import app as cli
from paroles.domain.eval_topics import SampledPassage

pytestmark = pytest.mark.integration

TOPICS = Path(__file__).parents[1] / "fixtures" / "topics"


async def invoke(*args: str) -> Result:
    return await asyncio.to_thread(CliRunner().invoke, cli, list(args))


@pytest.mark.usefixtures("commands_use_test_database")
async def test_topics_sample_writes_label_studio_tasks(
    sitting: Any, session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    dataset, out = tmp_path / "topics_v1", tmp_path / "annotation"
    async with session_factory() as session:
        rows = (await session.execute(text("SELECT id, person_id, text FROM passage"))).all()
        # A hidden statement: its passages are not shown, so they are not annotated either.
        hidden = await session.scalar(
            text(
                "UPDATE statement SET visibility = 'hidden_moderated' WHERE id ="
                " (SELECT statement_id FROM passage ORDER BY id LIMIT 1) RETURNING id"
            )
        )
        gone = set(
            await session.scalars(
                text("SELECT id FROM passage WHERE statement_id = :id"), {"id": hidden}
            )
        )
        await session.commit()
    left_out = tmp_path / "items.jsonl"
    # Passages already annotated elsewhere: ten of each speaker.
    excluded = [
        row.id
        for person in sitting.persons.values()
        for row in [r for r in rows if r.person_id == person.id and r.id not in gone][:10]
    ]
    left_out.write_text(
        "".join(json.dumps({"passage_id": str(passage)}) + "\n" for passage in excluded), "utf-8"
    )
    args = ["eval", "topics-sample", "--dataset", str(dataset), "--out", str(out)]
    args += ["--dir", str(TOPICS), "--size", "12", "--seed", "1", "--exclude", str(left_out)]

    done = await invoke(*args)
    again = await invoke(*args)

    assert done.exit_code == 0, done.output
    sample = read_jsonl(dataset / "sample.jsonl", SampledPassage)
    texts = {row.id: row.text for row in rows}
    persons = {row.id: row.person_id for row in rows}
    assert len(sample) == 12
    assert all(texts[item.passage_id] == item.text for item in sample)
    assert not {item.passage_id for item in sample} & (gone | set(excluded))
    # Each person in turn: six passages of each of the two speakers.
    assert sorted(
        sum(1 for item in sample if persons[item.passage_id] == person.id)
        for person in sitting.persons.values()
    ) == [6, 6]
    tasks = json.loads((out / "tasks.json").read_text("utf-8"))
    assert [task["data"]["item_id"] for task in tasks] == [str(item.passage_id) for item in sample]
    assert tasks[0]["data"]["passage"] == sample[0].text
    config = (out / "label_studio.xml").read_text("utf-8")
    assert 'alias="langues-regionales"' in config
    assert f"12 passages drawn among {len(rows) - len(gone)}" in done.output
    # The sample is what gets annotated: it is drawn once.
    assert again.exit_code == 1
    assert "already holds a sample" in again.output
