# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval verification…`: the evaluation of quote verification (roadmap S21, ADR-0034
point 20, docs/ops/eval-verification.md).

The set lives in ``evals/datasets/verification_text_v1/``: synthetic pages written before the
checks (``pages/``). ``verification-split`` adds the generated cases and cuts the pages in a dev
half and a locked test half; ``verification`` measures the checks on a half.
"""

import hashlib
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.eval_files import (
    DEV,
    TEST,
    check_lock,
    read_jsonl,
    read_verification_pages,
    visible_text,
    write_locked_halves,
)
from paroles.adapters.eval_results import (
    git_revision,
    read_thresholds,
    read_verification_config,
    write_leaderboard,
    write_result,
)
from paroles.adapters.web.extraction import InProcessReader
from paroles.application.evaluate_verification import evaluate_verification
from paroles.domain.errors import DomainError
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_stance import check_bounds, describe_bounds
from paroles.domain.eval_verification import (
    VerificationEvalResult,
    VerificationMetrics,
    VerificationPage,
    measure_verification,
    split_pages,
    with_mutations,
)
from paroles.domain.quote_match import METHOD_VERSION

GATE = "verification"


class Half(StrEnum):
    DEV = "dev"
    TEST = "test"


DatasetOption = Annotated[
    Path,
    typer.Option(
        "--dataset", file_okay=False, help="Folder of the set: evals/datasets/verification_text_v1."
    ),
]

# The version of the generated cases: a change to how they are made is a new version of the set.
GENERATOR = "mutations/1"


def _stop(exc: Exception) -> typer.Exit:
    typer.echo(str(exc), err=True)
    return typer.Exit(code=1)


def verification_split(*, dataset: DatasetOption) -> None:
    """Add the generated cases to the pages and cut them in two halves: dev, and test (locked).

    Every page stays whole in one half; each kind of page and each category is in both. Written
    once: the checks are tuned on dev, the figure read once on test.
    """
    try:
        pages = read_verification_pages(dataset)
        if not pages:
            raise EvalSetError(f"no page in {dataset / 'pages'}")
        complete = [with_mutations(page, visible_text(page.html)) for page in pages]
        dev, test = split_pages(complete)
        write_locked_halves(
            dataset,
            dev,
            test,
            generator=GENERATOR,
            dev_pages=[page.page_id for page in dev],
            test_pages=[page.page_id for page in test],
        )
    except DomainError as exc:
        raise _stop(exc) from None
    cases = sum(len(page.cases) for page in complete)
    written = cases - sum(len(page.cases) for page in pages)
    typer.echo(
        f"{len(pages)} pages, {cases} cases ({written} generated): {len(dev)} pages in dev, "
        f"{len(test)} in test (locked): {dataset}"
    )


_FIGURES = {
    "false_positive_rate": "false positive rate",
    "false_positive_rate_written": "false positive rate (written cases)",
    "in_scope_recall": "in-scope recall",
    "recall": "recall (all genuine cases)",
    "review_share": "review share",
    "agreement": "agreement",
}


def _print(name: str, split: str, report: VerificationMetrics, failures: list[str]) -> None:
    typer.echo(f"{name}: {report.cases} cases of {split}")
    for key, title in _FIGURES.items():
        measure = report.metrics.get(key)
        shown = (
            "undefined"
            if measure is None
            else f"{measure.value:.3f} [{measure.low:.3f}-{measure.high:.3f}]"
        )
        typer.echo(f"{title} {shown}")
    typer.echo(f"{'category':<24} {'role':<20} {'expected':<8} outcomes")
    for row in report.per_category:
        outcomes = ", ".join(f"{outcome} {count}" for outcome, count in row.outcomes.items())
        typer.echo(f"{row.category:<24} {row.role:<20} {row.expected:<8} {outcomes}")
    typer.echo(f"shown wrongly: {report.safety_count}")
    for case_id in (*report.false_positives, *report.known_limit_passes):
        typer.echo(f"  passed: {case_id}")
    for failure in failures:
        typer.echo(f"bound NOT met: {failure}")


def verification(
    *,
    config_path: Annotated[
        Path,
        typer.Option("--config", dir_okay=False, help="evals/configs/verification/<name>.yaml"),
    ],
    dataset: DatasetOption,
    split: Annotated[
        Half, typer.Option("--split", help="dev to tune the checks; test for the final run.")
    ] = Half.DEV,
    results: Annotated[
        Path | None,
        typer.Option(
            "--results", file_okay=False, help="Folder of results (default: evals/results)."
        ),
    ] = None,
    thresholds: Annotated[
        Path | None,
        typer.Option("--thresholds", dir_okay=False, help="Default: evals/thresholds.yaml."),
    ] = None,
) -> None:
    """Measure the quote checks on a half of the set: no network, no database, no cost.

    Writes evals/results/<date>_<revision>_<set>-<split>_<config>.json (with every case whose
    outcome is not the expected one, and why) and regenerates LEADERBOARD.md. Says whether the
    bounds of evals/thresholds.yaml hold.
    """
    split_file = dataset / (TEST if split is Half.TEST else DEV)
    root = dataset.resolve().parent.parent
    reader = InProcessReader()
    try:
        config = read_verification_config(config_path)
        if not split_file.exists():
            raise EvalSetError(
                f"{split_file} does not exist: run `paroles eval verification-split` first"
            )
        if split is Half.TEST and (problems := check_lock(dataset)):
            raise EvalSetError("; ".join(problems))
        bounds_file = thresholds or root / "thresholds.yaml"
        bounds = read_thresholds(bounds_file).get(GATE, {}) if bounds_file.exists() else {}
        checked = evaluate_verification(reader, read_jsonl(split_file, VerificationPage))
    except DomainError as exc:
        raise _stop(exc) from None
    report = measure_verification([(item.case, item.outcome) for item in checked])
    failures = check_bounds(report.metrics, bounds)
    _print(config.name, split.value, report, failures)
    if bounds and not failures:
        typer.echo(f"bound met: {describe_bounds(bounds)}")
    folder = results if results is not None else root / "results"
    result = VerificationEvalResult(
        config=config,
        dataset=dataset.resolve().name,
        split=split.value,
        split_sha256=hashlib.sha256(split_file.read_bytes()).hexdigest(),
        git_revision=git_revision(Path.cwd(), ignore=folder),
        run_at=datetime.now(UTC),
        systems={"method_version": METHOD_VERSION, "extractor": reader.version},
        report=report,
        misses=tuple(miss for item in checked if (miss := item.miss()) is not None),
    )
    path = write_result(folder, result)
    try:
        write_leaderboard(folder)
    except DomainError as exc:
        raise _stop(exc) from None
    typer.echo(f"written to {path}")
