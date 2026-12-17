# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval verification…`: the evaluation of quote verification (roadmap S21, ADR-0034
point 20, docs/ops/eval-verification.md).

The set lives in ``evals/datasets/verification_text_v1/``: synthetic pages written before the
checks (``pages/``). ``verification-split`` adds the generated cases and cuts the pages in a dev
half and a locked test half.
"""

from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.eval_files import (
    read_verification_pages,
    visible_text,
    write_locked_halves,
)
from paroles.domain.errors import DomainError
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_verification import split_pages, with_mutations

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
