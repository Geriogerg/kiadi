# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval …`: the evaluation set (roadmap S08, docs/07-evaluation.md).

A set lives in one folder, ``evals/datasets/<version>/``. The cycle: ``build-pool`` (candidates
to annotate), ``export-ls`` (tasks for Label Studio), ``import-ls`` (the annotations back),
``gold`` (gold labels and qrels), ``agreement`` (between annotators), ``split`` (dev and the
locked test split). Then ``retrieval`` measures a search system on a split (S09), ``stance``
a stance classifier on a split or on the synthetic smoke cases (S10), and ``leaderboard``
regenerates ``evals/results/LEADERBOARD.md``.
"""

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.eval_files import (
    HYPOTHESES,
    ITEMS,
    ORIGINS,
    QRELS,
    append_jsonl,
    check_lock,
    read_hypotheses,
    read_jsonl,
    write_jsonl,
    write_split,
)
from paroles.adapters.eval_results import (
    git_revision,
    read_retrieval_config,
    read_stance_config,
    write_leaderboard,
    write_result,
)
from paroles.adapters.label_studio import from_export, to_tasks
from paroles.adapters.ml.cassettes import CassetteTransport
from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.rerankers import load_reranker
from paroles.adapters.ml.stance_classifiers import build_stance_classifier, prompt_examples
from paroles.application.build_pool import BuildPool, Pool
from paroles.application.evaluate_retrieval import EvaluateRetrieval, RetrievalRun
from paroles.application.evaluate_stance import EvaluateStance, StanceRun
from paroles.cli.eval_topics import topics, topics_import, topics_sample
from paroles.cli.eval_verification import verification, verification_split
from paroles.domain.errors import DomainError
from paroles.domain.eval_agreement import (
    ALPHA_THRESHOLD,
    STANCE_VALUES,
    AgreementReport,
    measure_agreement,
)
from paroles.domain.eval_gold import settle_gold
from paroles.domain.eval_passes import first_pass, merge_annotations, second_pass
from paroles.domain.eval_retrieval import (
    HEADLINE_K,
    RetrievalConfig,
    RetrievalResult,
    measure_retrieval,
    qrels_from_items,
)
from paroles.domain.eval_set import JudgedItem, PoolOrigin, Qrel
from paroles.domain.eval_split import leaked_examples, split_by_hypothesis
from paroles.domain.eval_stance import (
    StanceCase,
    StanceConfig,
    StanceEvalResult,
    StanceMetrics,
    cases_from_split,
    measure_stance,
)
from paroles.ports.stance import StanceClassifier
from paroles.settings import get_settings

eval_app = typer.Typer(no_args_is_help=True, help="The evaluation set (S08).")

DatasetOption = Annotated[
    Path,
    typer.Option(
        "--dataset",
        exists=True,
        file_okay=False,
        help="Folder of the set, e.g. evals/datasets/v1.",
    ),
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
        hypotheses = read_hypotheses(dataset / HYPOTHESES)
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
    stance = f"stance alpha (nominal, {report.stance_units} passages both found relevant)"
    if report.stance_alpha is None:
        typer.echo(f"{stance}: undefined, {report.stance_alpha_undefined}")
    else:
        verdict = (
            "meets the 0.67 threshold"
            if report.stance_alpha >= ALPHA_THRESHOLD
            else "below the 0.67 threshold: review the guide and annotate again"
        )
        typer.echo(f"{stance}: {report.stance_alpha:.3f}, {verdict}")
    labels = "label alpha (nominal, off_subject for relevance 0)"
    if report.label_alpha is None:
        typer.echo(f"{labels}: undefined, {report.label_alpha_undefined}")
    else:
        typer.echo(f"{labels}: {report.label_alpha:.3f}")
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
        hypotheses = read_hypotheses(dataset / HYPOTHESES)
        items = read_jsonl(dataset / ITEMS, JudgedItem)
    except DomainError as exc:
        raise _stop(exc) from None
    _print_agreement(measure_agreement(items, hypotheses))


class AnnotationPass(StrEnum):
    FIRST = "first"
    SECOND = "second"
    ADJUDICATION = "adjudication"


@eval_app.command("export-ls")
def export_label_studio(
    *,
    dataset: DatasetOption,
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="JSON file of tasks.")],
    annotation_pass: Annotated[
        AnnotationPass, typer.Option("--pass", help="Which items: see the guide.")
    ] = AnnotationPass.FIRST,
    share: Annotated[
        float, typer.Option("--share", min=0.0, max=1.0, help="Second pass: items labelled twice.")
    ] = 0.3,
    seed: Annotated[int, typer.Option("--seed")] = 42,
) -> None:
    """Write the tasks of one pass of annotation, to import into a Label Studio project.

    first: the items nobody labelled. second: every item of a sensitive hypothesis and a sample
    of the others labelled once, until SHARE of the items are labelled twice; use a project of
    its own, so that the second annotator does not see the first labels. adjudication: the items
    in conflict, with the labels so far.
    """
    try:
        hypotheses = read_hypotheses(dataset / HYPOTHESES)
        items = read_jsonl(dataset / ITEMS, JudgedItem)
        match annotation_pass:
            case AnnotationPass.FIRST:
                chosen = first_pass(items)
            case AnnotationPass.SECOND:
                chosen = second_pass(items, hypotheses, share=share, seed=seed)
            case AnnotationPass.ADJUDICATION:
                chosen = list(settle_gold(items).conflicts)
        tasks = to_tasks(
            chosen, hypotheses, show_earlier=annotation_pass is AnnotationPass.ADJUDICATION
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(tasks, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    except (DomainError, ValueError, OSError) as exc:
        raise _stop(exc) from None
    typer.echo(f"{len(tasks)} tasks of the {annotation_pass} pass written to {out}")


def _annotator_mapping(pairs: list[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for pair in pairs:
        user, _, pseudonym = pair.partition("=")
        if not user.strip().isdigit() or not pseudonym.strip():
            raise typer.BadParameter(f"{pair!r}: expected USER_ID=PSEUDONYM, e.g. 2=ann1")
        if int(user) in mapping:
            raise typer.BadParameter(f"user {int(user)} is mapped twice")
        if pseudonym.strip() in mapping.values():
            # Two users under one pseudonym: the label of one would replace the other's.
            raise typer.BadParameter(f"{pseudonym.strip()} is given to two users")
        mapping[int(user)] = pseudonym.strip()
    return mapping


@eval_app.command("import-ls")
def import_label_studio(
    export: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="JSON export of Label Studio.")
    ],
    *,
    dataset: DatasetOption,
    annotators: Annotated[
        list[str] | None,
        typer.Option(
            "--annotator",
            help="Label Studio user ID and its pseudonym, e.g. 2=ann1 (repeat for each user).",
        ),
    ] = None,
) -> None:
    """Merge the labels of a Label Studio JSON export into the items of the set.

    Never commit the export itself: keep it out of the repository. Only pseudonyms enter the
    files. A newer label of the same annotator replaces the older one.
    """
    try:
        mapping = _annotator_mapping(annotators or [])
        imported = from_export(json.loads(export.read_text(encoding="utf-8")), annotators=mapping)
        items = read_jsonl(dataset / ITEMS, JudgedItem)
        merged = merge_annotations(items, imported.labels)
    except (DomainError, ValueError) as exc:
        raise _stop(exc) from None
    write_jsonl(dataset / ITEMS, merged)
    typer.echo(f"{len(imported.labels)} labels imported, {imported.cancelled} skipped tasks")


@eval_app.command("gold")
def gold(*, dataset: DatasetOption) -> None:
    """Set the gold label of each item and write the relevance judgments (qrels.jsonl).

    Lists the items in conflict: export them with ``export-ls --pass adjudication``.
    """
    try:
        report = settle_gold(read_jsonl(dataset / ITEMS, JudgedItem))
    except DomainError as exc:
        raise _stop(exc) from None
    write_jsonl(dataset / ITEMS, report.items)
    qrels = [
        Qrel(
            hypothesis_id=item.hypothesis_id,
            passage_id=item.passage_id,
            relevance=item.gold.relevance,
        )
        for item in report.items
        if item.gold is not None
    ]
    write_jsonl(dataset / QRELS, qrels)
    conflicts = len(report.conflicts)
    typer.echo(
        f"{len(qrels)} gold labels, {conflicts} conflict{'s' if conflicts != 1 else ''}, "
        f"{report.unlabelled} item{'s' if report.unlabelled != 1 else ''} not labelled"
    )
    for item in report.conflicts:
        typer.echo(f"conflict: {item.item_id} ({item.hypothesis_id})")


@eval_app.command("build-pool")
def build_pool(
    *,
    dataset: DatasetOption,
    k: Annotated[
        int, typer.Option("--k", min=1, max=100, help="Top k of each system.")
    ] = HEADLINE_K,
    seed: Annotated[int, typer.Option("--seed", help="Order of the new candidates.")] = 42,
    reranker_name: Annotated[
        str | None,
        typer.Option(
            "--reranker", help="Also the hybrid reranked by this model (bge-reranker-v2-m3…)."
        ),
    ] = None,
) -> None:
    """Add to the pool the top k passages of each system for every hypothesis.

    The systems: full text, vectors (the model of the index, PAROLES_EMBEDDER), hybrid and,
    with --reranker, hybrid reranked.
    Candidates already in items.jsonl are skipped: run again with another model or a larger k,
    it adds only what is new. Which system proposed what goes to origins.jsonl.
    """
    settings = get_settings()
    try:
        hypotheses = read_hypotheses(dataset / HYPOTHESES)
        existing = read_jsonl(dataset / ITEMS, JudgedItem)
        known_origins = read_jsonl(dataset / ORIGINS, PoolOrigin)
    except DomainError as exc:
        raise _stop(exc) from None

    async def run() -> Pool:
        engine = create_engine(settings)
        try:
            return await BuildPool(
                lambda: SqlUnitOfWork(create_session_factory(engine)),
                embedder,
                k=k,
                reranker=reranker,
            ).run(hypotheses, existing=existing, seed=seed, existing_origins=known_origins)
        finally:
            await engine.dispose()

    try:
        embedder = load_embedder(settings)
        reranker = load_reranker(settings, name=reranker_name or "none")
        pool = asyncio.run(run())
    except DomainError as exc:
        raise _stop(exc) from None
    append_jsonl(dataset / ITEMS, pool.items)
    append_jsonl(dataset / ORIGINS, pool.origins)
    typer.echo(f"{len(pool.items)} new candidates for {len(hypotheses)} hypotheses")


class Split(StrEnum):
    DEV = "dev"
    TEST = "test"


ResultsOption = Annotated[
    Path | None,
    typer.Option(
        "--results",
        file_okay=False,
        help="Folder of results and LEADERBOARD.md (default: evals/results, next to datasets/).",
    ),
]


def _check_split(dataset: Path, split: Split, split_file: Path) -> None:
    """Raises: ValueError if the split is absent, or is the test split and its lock is broken."""
    if not split_file.exists():
        raise ValueError(f"{split_file} does not exist: run `paroles eval split` first")
    if split is Split.TEST and (problems := check_lock(dataset)):
        raise ValueError("; ".join(problems))


def _check_examples(dataset: Path, examples: str) -> None:
    """Raises: ValueError if the prompt examples quote a passage of a statement of the test split.

    Every file of the set that holds passages is read: the pool, then both splits (roadmap R13).
    """
    test_file = dataset / f"{Split.TEST}.jsonl"
    if not examples or not test_file.exists():
        return
    test = read_jsonl(test_file, JudgedItem)
    files = (dataset / ITEMS, dataset / f"{Split.DEV}.jsonl", test_file)
    items = [item for path in files if path.exists() for item in read_jsonl(path, JudgedItem)]
    if leaked := leaked_examples(examples, items, test=test):
        raise ValueError(
            "the prompt examples quote passages of statements of the test split: "
            + ", ".join(leaked)
        )


def _results_folder(dataset: Path, results: Path | None) -> Path:
    return results if results is not None else dataset.resolve().parent.parent / "results"


@eval_app.command("retrieval")
def retrieval(
    *,
    config_path: Annotated[
        Path, typer.Option("--config", dir_okay=False, help="evals/configs/<name>.yaml")
    ],
    dataset: DatasetOption,
    split: Annotated[
        Split, typer.Option("--split", help="Tune on dev only; test is for the final run.")
    ] = Split.DEV,
    results: ResultsOption = None,
) -> None:
    """Measure one search system on the hypotheses of a split, against its gold relevance.

    Writes evals/results/<date>_<revision>_<config>.json and regenerates LEADERBOARD.md. A
    dense or hybrid config needs the vector index to hold its embedder's vectors.
    """
    split_file = dataset / f"{split}.jsonl"
    try:
        config = read_retrieval_config(config_path)
        _check_split(dataset, split, split_file)
        items = read_jsonl(split_file, JudgedItem)
        qrels = qrels_from_items(items)
        hypotheses = [h for h in read_hypotheses(dataset / HYPOTHESES) if h.id in qrels]
    except (DomainError, ValueError) as exc:
        raise _stop(exc) from None
    settings = get_settings()
    try:
        embedder = (
            None if config.embedder is None else load_embedder(settings, name=config.embedder)
        )
        reranker = load_reranker(settings, name=config.reranker) if config.reranker else None
    except DomainError as exc:
        raise _stop(exc) from None

    async def run() -> RetrievalRun:
        engine = create_engine(settings)
        try:
            return await EvaluateRetrieval(
                lambda: SqlUnitOfWork(create_session_factory(engine)),
                config,
                embedder=embedder,
                reranker=reranker,
            ).run(hypotheses)
        finally:
            await engine.dispose()

    try:
        done = asyncio.run(run())
        report = measure_retrieval(config, done.rankings, qrels, done.latencies)
    except DomainError as exc:
        raise _stop(exc) from None
    folder = _results_folder(dataset, results)
    result = RetrievalResult(
        config=config,
        dataset=dataset.resolve().name,
        split=split.value,
        split_sha256=hashlib.sha256(split_file.read_bytes()).hexdigest(),
        git_revision=git_revision(Path.cwd(), ignore=folder),
        run_at=datetime.now(UTC),
        systems=done.systems,
        report=report,
    )
    path = write_result(folder, result)
    try:
        write_leaderboard(folder)
    except DomainError as exc:
        raise _stop(exc) from None
    _print_retrieval(config, result)
    typer.echo(f"written to {path}")


def _print_retrieval(config: RetrievalConfig, result: RetrievalResult) -> None:
    report = result.report
    typer.echo(
        f"{config.name} on {result.dataset}/{result.split}: {report.evaluated} of "
        f"{report.hypotheses} hypotheses with a relevant passage"
    )
    for name, value in report.metrics.items():
        typer.echo(f"{name}: {value.value:.3f} [{value.low:.3f}-{value.high:.3f}]")
    for name, value in report.latency_ms.items():
        typer.echo(f"latency {name}: {value.value:.0f} ms [{value.low:.0f}-{value.high:.0f}]")


@eval_app.command("stance")
def stance(
    *,
    config_path: Annotated[
        Path, typer.Option("--config", dir_okay=False, help="evals/configs/stance/<name>.yaml")
    ],
    dataset: Annotated[
        Path | None,
        typer.Option(
            "--dataset", exists=True, file_okay=False, help="Folder of the set: measure a split."
        ),
    ] = None,
    split: Annotated[
        Split, typer.Option("--split", help="Tune on dev only; test is for the final run.")
    ] = Split.DEV,
    cases_path: Annotated[
        Path | None,
        typer.Option(
            "--cases",
            exists=True,
            dir_okay=False,
            help="Synthetic cases instead of a split: tests/fixtures/stance/smoke.jsonl.",
        ),
    ] = None,
    cassette: Annotated[
        Path | None,
        typer.Option(
            "--cassette",
            dir_okay=False,
            help="With --cases: replay the Mistral answers of this file, no key needed.",
        ),
    ] = None,
    record: Annotated[
        bool,
        typer.Option(
            "--record", help="Call Mistral and write the cassette afresh (needs the key)."
        ),
    ] = False,
    results: ResultsOption = None,
) -> None:
    """Measure one stance classifier on a split of the set, or on synthetic cases.

    On a split: writes evals/results/<date>_<revision>_<set>-<split>_<config>.json and
    regenerates LEADERBOARD.md. On --cases: prints the report only. Live calls to Mistral are
    paid; the run prints what it cost (not capped by the monthly budget, not in the ledger).
    """
    if (dataset is None) == (cases_path is None):
        raise _stop(ValueError("give either --dataset or --cases"))
    if cassette is not None and dataset is not None:
        raise _stop(ValueError("cassettes replay the synthetic cases only: use --cases"))
    if record and cassette is None:
        raise _stop(ValueError("--record writes a cassette: give --cassette"))
    split_file = None if dataset is None else dataset / f"{split}.jsonl"
    try:
        config = read_stance_config(config_path)
        if dataset is not None and split_file is not None:
            _check_split(dataset, split, split_file)
            _check_examples(dataset, prompt_examples(config))
            cases = cases_from_split(
                read_jsonl(split_file, JudgedItem), read_hypotheses(dataset / HYPOTHESES)
            )
        else:
            assert cases_path is not None  # noqa: S101 (checked above)
            cases = read_jsonl(cases_path, StanceCase)
        settings = get_settings()
        classifier = build_stance_classifier(
            config,
            settings,
            transport=None if cassette is None else CassetteTransport(cassette, record=record),
            replay=cassette is not None and not record,
        )
        done = asyncio.run(_run_stance(classifier, config, cases, warm_up=cassette is None))
        report = measure_stance(config, cases, done.outcomes)
    except (DomainError, ValueError) as exc:
        raise _stop(exc) from None
    source = cases_path.name if cases_path is not None else f"{split}"
    _print_stance(config, source, report, done)
    if dataset is None or split_file is None:
        return
    folder = _results_folder(dataset, results)
    result = StanceEvalResult(
        config=config,
        dataset=dataset.resolve().name,
        split=split.value,
        split_sha256=hashlib.sha256(split_file.read_bytes()).hexdigest(),
        git_revision=git_revision(Path.cwd(), ignore=folder),
        run_at=datetime.now(UTC),
        systems=done.systems,
        report=report,
    )
    path = write_result(folder, result)
    try:
        write_leaderboard(folder)
    except DomainError as exc:
        raise _stop(exc) from None
    typer.echo(f"written to {path}")


async def _run_stance(
    classifier: StanceClassifier, config: StanceConfig, cases: list[StanceCase], *, warm_up: bool
) -> StanceRun:
    try:
        evaluate = EvaluateStance(classifier, concurrency=config.concurrency, warm_up=warm_up)
        return await evaluate.run(cases)
    finally:
        await classifier.aclose()


def _print_classes(report: StanceMetrics) -> None:
    """Each class (support, precision, recall, F1; "-" when undefined), then the confusion."""

    def figure(value: float | None) -> str:
        return "-" if value is None else f"{value:.3f}"

    width = max(len(column) for row in report.confusion.values() for column in row)
    typer.echo("per class (support, precision, recall, F1):")
    for label, scores in report.per_class.items():
        figures = (scores.precision, scores.recall, scores.f1)
        typer.echo(
            f"{label:>{width}} {scores.support:>{width}} "
            + " ".join(f"{figure(value):>{width}}" for value in figures)
        )
    typer.echo("confusion (rows: gold, columns: shown):")
    columns = next(iter(report.confusion.values()), {})
    typer.echo(" " * width + " " + " ".join(f"{column:>{width}}" for column in columns))
    for label, row in report.confusion.items():
        typer.echo(f"{label:>{width}} " + " ".join(f"{n:>{width}}" for n in row.values()))


def _print_stance(config: StanceConfig, source: str, report: StanceMetrics, run: StanceRun) -> None:
    typer.echo(
        f"{config.name} ({run.systems['engine_version']}, {run.systems['prompt_version']}) on "
        f"{source}: {report.cases} cases, {report.hypotheses} hypotheses, {report.errors} errors"
    )
    for name, value in report.metrics.items():
        typer.echo(f"{name}: {value.value:.3f} [{value.low:.3f}-{value.high:.3f}]")
    for name, value in report.latency_ms.items():
        typer.echo(f"latency {name}: {value.value:.0f} ms [{value.low:.0f}-{value.high:.0f}]")
    _print_classes(report)
    typer.echo(
        f"cost per search ({config.passages_per_search} passages): "
        f"{report.cost_per_search_eur:.4f} €"
    )
    typer.echo(f"cost of the run: {run.cost_eur:.4f} €")


eval_app.command("topics-sample")(topics_sample)
eval_app.command("topics-import")(topics_import)
eval_app.command("topics")(topics)
eval_app.command("verification-split")(verification_split)
eval_app.command("verification")(verification)


@eval_app.command("leaderboard")
def leaderboard(
    *,
    results: Annotated[
        Path, typer.Option("--results", file_okay=False, help="Folder of the results.")
    ],
) -> None:
    """Regenerate LEADERBOARD.md from every result of the folder."""
    try:
        path = write_leaderboard(results)
    except DomainError as exc:
        raise _stop(exc) from None
    typer.echo(f"written to {path}")
