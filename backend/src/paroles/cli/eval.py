# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval …`: the evaluation set (roadmap S08, docs/07-evaluation.md).

A set lives in one folder, ``evals/datasets/<version>/``. The cycle: ``build-pool`` (candidates
to annotate), ``export-ls`` (tasks for Label Studio), ``import-ls`` (the annotations back),
``gold`` (gold labels and qrels), ``agreement`` (between annotators), ``split`` (dev and the
locked test split).
"""

from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.eval_files import HYPOTHESES, ITEMS, read_jsonl, write_split
from paroles.domain.errors import DomainError
from paroles.domain.eval_set import Hypothesis, JudgedItem
from paroles.domain.eval_split import split_by_hypothesis

eval_app = typer.Typer(no_args_is_help=True, help="The evaluation set (S08).")

DatasetOption = Annotated[
    Path,
    typer.Option("--dataset", file_okay=False, help="Folder of the set, e.g. evals/datasets/v1."),
]


def _stop(exc: Exception) -> typer.Exit:
    typer.echo(f"Stopped: {exc}", err=True)
    return typer.Exit(code=1)


@eval_app.command("split")
def split(
    *,
    dataset: DatasetOption,
    seed: Annotated[int, typer.Option("--seed")] = 42,
    test_ratio: Annotated[
        float, typer.Option("--test-ratio", min=0.0, max=1.0, help="Share of items in test.")
    ] = 0.6,
) -> None:
    """Split the judged items into dev and test, by hypothesis, and lock the test split.

    Every item needs a gold label (run ``paroles eval gold`` first). Written once: the command
    refuses a folder that already holds a test split.
    """
    try:
        hypotheses = read_jsonl(dataset / HYPOTHESES, Hypothesis)
        items = read_jsonl(dataset / ITEMS, JudgedItem)
        result = split_by_hypothesis(items, hypotheses, test_ratio=test_ratio, seed=seed)
        write_split(dataset, result, seed=seed, test_ratio=test_ratio)
    except (DomainError, ValueError) as exc:
        raise _stop(exc) from None
    typer.echo(
        f"dev: {len(result.dev)} items, {len(result.dev_hypotheses)} hypotheses; "
        f"test: {len(result.test)} items, {len(result.test_hypotheses)} hypotheses (locked)"
    )
