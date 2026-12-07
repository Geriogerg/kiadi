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
from paroles.domain.eval_agreement import (
    ALPHA_THRESHOLD,
    STANCE_VALUES,
    AgreementReport,
    measure_agreement,
)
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


def _share(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "-"


def _print_agreement(report: AgreementReport) -> None:
    typer.echo(f"annotated items: {report.annotated} of {report.items}")
    typer.echo(
        f"double-annotated: {report.double} ({_share(report.double, report.annotated)}), target 30%"
    )
    typer.echo(
        f"sensitive hypotheses: {report.sensitive_double} of {report.sensitive_annotated} items "
        "double-annotated, target all"
    )
    if report.stance_alpha is None:
        typer.echo(f"stance alpha (nominal): undefined, {report.stance_alpha_undefined}")
    else:
        verdict = (
            "meets"
            if report.stance_alpha >= ALPHA_THRESHOLD
            else "below the 0.67 threshold: review the guide and annotate again"
        )
        typer.echo(f"stance alpha (nominal): {report.stance_alpha:.3f}, {verdict}")
    if report.relevance_kappa is None:
        typer.echo(f"relevance kappa (linear): undefined, {report.relevance_kappa_undefined}")
    else:
        typer.echo(f"relevance kappa (linear): {report.relevance_kappa:.3f}")
    typer.echo("stance confusion (rows: first annotator, columns: second):")
    width = max(len(value) for value in STANCE_VALUES)
    typer.echo(" " * width + " " + " ".join(f"{value:>{width}}" for value in STANCE_VALUES))
    for value, row in zip(STANCE_VALUES, report.confusion, strict=True):
        typer.echo(f"{value:>{width}} " + " ".join(f"{count:>{width}}" for count in row))


@eval_app.command("agreement")
def agreement(*, dataset: DatasetOption) -> None:
    """Agreement between annotators: alpha on the stance, kappa on the relevance."""
    try:
        hypotheses = read_jsonl(dataset / HYPOTHESES, Hypothesis)
        items = read_jsonl(dataset / ITEMS, JudgedItem)
    except DomainError as exc:
        raise _stop(exc) from None
    _print_agreement(measure_agreement(items, hypotheses))
