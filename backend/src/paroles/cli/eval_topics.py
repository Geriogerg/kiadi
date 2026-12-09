# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles eval topics…`: the evaluation of themes (roadmap S14, docs/ops/eval-topics.md).

The set lives in ``evals/datasets/topics_v1/``. ``topics-sample`` draws the passages to
annotate and writes the Label Studio tasks; ``topics-import`` reads the annotations back and
cuts them in a dev half and a locked test half; ``topics`` measures a system on a half.
"""

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.eval_files import (
    DEV,
    SAMPLE,
    TEST,
    check_lock,
    read_jsonl,
    write_jsonl,
    write_topic_halves,
)
from paroles.adapters.eval_results import (
    git_revision,
    read_thresholds,
    read_topics_config,
    write_leaderboard,
    write_result,
)
from paroles.adapters.label_studio import (
    topic_tasks,
    topics_from_export,
    topics_labeling_config,
)
from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.mistral_topics import mistral_topics
from paroles.adapters.sources.registry_files import TOPICS_FILE, load_topics
from paroles.application.evaluate_topics import EvaluateTopics, TopicsRun
from paroles.application.label_topics import LabelTopics
from paroles.domain.errors import DomainError
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_stance import check_bounds
from paroles.domain.eval_topics import (
    PoolPassage,
    SampledPassage,
    TopicItem,
    TopicsEvalResult,
    TopicsMetrics,
    check_gold,
    draw_sample,
    measure_topics,
    split_halves,
)
from paroles.domain.topics import Taxonomy
from paroles.ports.topics import TopicArbiter
from paroles.settings import Settings, get_settings

GATE = "topics"


class Half(StrEnum):
    DEV = "dev"
    TEST = "test"


DatasetOption = Annotated[
    Path,
    typer.Option("--dataset", file_okay=False, help="Folder of the set: evals/datasets/topics_v1."),
]
RegistryOption = Annotated[
    Path | None,
    typer.Option("--dir", help="Folder of topics.yaml (default: the settings' registry)."),
]


def _stop(exc: Exception) -> typer.Exit:
    typer.echo(str(exc), err=True)
    return typer.Exit(code=1)


def _taxonomy(settings: Settings, directory: Path | None) -> Taxonomy:
    return Taxonomy(load_topics((directory or settings.registry_dir) / TOPICS_FILE))


async def _pool(settings: Settings) -> list[PoolPassage]:
    engine = create_engine(settings)
    try:
        async with SqlUnitOfWork(create_session_factory(engine)) as uow:
            return list(await uow.topics.annotation_pool())
    finally:
        await engine.dispose()


def _excluded(path: Path | None) -> set[UUID]:
    """The ``passage_id`` of each line of a JSON Lines file (the items of another set)."""
    if path is None:
        return set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        return {UUID(json.loads(line)["passage_id"]) for line in lines if line.strip()}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise EvalSetError(f"{path}: each line must hold a passage_id ({exc})") from None


def topics_sample(
    *,
    dataset: DatasetOption,
    out: Annotated[
        Path,
        typer.Option(
            "--out", file_okay=False, help="Folder of the Label Studio files (not committed)."
        ),
    ],
    directory: RegistryOption = None,
    size: Annotated[int, typer.Option("--size", min=1, help="Passages to annotate.")] = 200,
    seed: Annotated[int, typer.Option("--seed")] = 42,
    exclude: Annotated[
        Path | None,
        typer.Option(
            "--exclude",
            exists=True,
            dir_okay=False,
            help="JSON Lines whose passage_id are left out, e.g. evals/datasets/v1/items.jsonl.",
        ),
    ] = None,
) -> None:
    """Draw the passages to annotate with themes, each person in turn.

    Writes sample.jsonl in the set (once: the sample is what was annotated), and tasks.json
    and label_studio.xml (one choice per theme of topics.yaml) in --out, for Label Studio.
    """
    settings = get_settings()
    sample_file = dataset / SAMPLE
    try:
        if sample_file.exists():
            raise EvalSetError(
                f"{sample_file} already holds a sample: annotate it, or start a new version of "
                "the set"
            )
        taxonomy = _taxonomy(settings, directory)
        pool = asyncio.run(_pool(settings))
        sample = draw_sample(pool, size=size, seed=seed, exclude=_excluded(exclude))
    except DomainError as exc:
        raise _stop(exc) from None
    dataset.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    write_jsonl(sample_file, sample)
    (out / "tasks.json").write_text(
        json.dumps(topic_tasks(sample), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (out / "label_studio.xml").write_text(topics_labeling_config(taxonomy), encoding="utf-8")
    typer.echo(
        f"{len(sample)} passages drawn among {len(pool)} (seed {seed}): {sample_file}; "
        f"tasks and labelling config for Label Studio in {out}"
    )


def topics_import(
    *,
    dataset: DatasetOption,
    export: Annotated[
        Path,
        typer.Option("--export", exists=True, dir_okay=False, help="Label Studio's JSON export."),
    ],
    directory: RegistryOption = None,
) -> None:
    """Read the annotated themes back and cut them in two halves: dev, and test (locked).

    Every passage of sample.jsonl must be annotated once, with themes of topics.yaml or "none".
    Written once: the threshold is chosen on dev, the figure read once on test.
    """
    settings = get_settings()
    try:
        taxonomy = _taxonomy(settings, directory)
        sample = read_jsonl(dataset / SAMPLE, SampledPassage)
        if not sample:
            raise EvalSetError(
                f"{dataset / SAMPLE} is absent or empty: run `paroles eval topics-sample` first"
            )
        raw: Any = json.loads(export.read_text(encoding="utf-8"))
        themes = topics_from_export(raw, taxonomy.slugs)
        texts = {passage.passage_id: passage.text for passage in sample}
        missing = texts.keys() - themes.keys()
        foreign = themes.keys() - texts.keys()
        if missing or foreign:
            raise EvalSetError(
                f"{len(missing)} passages of the sample are not in the export, and "
                f"{len(foreign)} of the export are not in the sample"
            )
        items = [
            TopicItem(passage_id=passage_id, text=texts[passage_id], topics=themes[passage_id])
            for passage_id in texts
        ]
        dev, test = split_halves(items)
        write_topic_halves(
            dataset, dev, test, taxonomy_version=taxonomy.version, topics=taxonomy.slugs
        )
    except (DomainError, json.JSONDecodeError) as exc:
        raise _stop(exc) from None
    typer.echo(f"{len(dev)} passages in dev, {len(test)} in test (locked): {dataset}")


async def _run(
    evaluate: EvaluateTopics, items: list[TopicItem], arbiter: TopicArbiter | None
) -> TopicsRun:
    try:
        return await evaluate.run(items)
    finally:
        if arbiter is not None:
            await arbiter.aclose()


def _print(name: str, split: str, report: TopicsMetrics, bounds: list[str] | None) -> None:
    typer.echo(
        f"{name}: {report.passages} passages of {split}, {report.without_gold_topic} without a "
        f"gold theme, {report.without_predicted_topic} without a predicted theme"
    )
    titles = {
        "micro_f1": "micro-F1",
        "macro_f1": "macro-F1",
        "micro_precision": "precision",
        "micro_recall": "recall",
    }
    for key, title in titles.items():
        measure = report.metrics.get(key)
        shown = (
            "undefined"
            if measure is None
            else f"{measure.value:.3f} [{measure.low:.3f}-{measure.high:.3f}]"
        )
        typer.echo(f"{title} {shown}")
    typer.echo(f"{'theme':<28} {'gold':>5} {'pred':>5} {'P':>6} {'R':>6} {'F1':>6}")
    for figures in report.per_topic:
        cells = (figures.precision, figures.recall, figures.f1)
        shown = " ".join(f"{'-' if value is None else f'{value:.2f}':>6}" for value in cells)
        typer.echo(f"{figures.slug:<28} {figures.support:>5} {figures.predicted:>5} {shown}")
    if report.arbitrated:
        typer.echo(
            f"{report.arbitrated} passages arbitrated ({report.errors} errors), "
            f"{report.cost_eur:.4f} € spent"
        )
    if bounds is not None:
        for failure in bounds:
            typer.echo(f"bound NOT met: {failure}")


def topics(
    *,
    config_path: Annotated[
        Path, typer.Option("--config", dir_okay=False, help="evals/configs/topics/<name>.yaml")
    ],
    dataset: DatasetOption,
    split: Annotated[
        Half, typer.Option("--split", help="dev to choose the threshold; test for the final run.")
    ] = Half.DEV,
    directory: RegistryOption = None,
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
    """Measure one system of themes on a half of the annotated set.

    Writes evals/results/<date>_<revision>_<set>-<split>_<config>.json and regenerates
    LEADERBOARD.md. Says whether the bounds of evals/thresholds.yaml hold. A config with an
    arbiter calls Mistral for the close themes: paid, and the run prints what it cost.
    """
    settings = get_settings()
    split_file = dataset / (TEST if split is Half.TEST else DEV)
    root = dataset.resolve().parent.parent
    arbiter: TopicArbiter | None = None
    try:
        if split not in ("dev", "test"):
            raise EvalSetError("--split is dev or test")
        config = read_topics_config(config_path)
        if not split_file.exists():
            raise EvalSetError(
                f"{split_file} does not exist: run `paroles eval topics-import` first"
            )
        if split is Half.TEST and (problems := check_lock(dataset)):
            raise EvalSetError("; ".join(problems))
        taxonomy = _taxonomy(settings, directory)
        items = read_jsonl(split_file, TopicItem)
        check_gold(items, taxonomy.slugs)
        bounds_file = thresholds or root / "thresholds.yaml"
        bounds = read_thresholds(bounds_file).get(GATE, {}) if bounds_file.exists() else {}
        if config.arbiter:
            arbiter = mistral_topics(settings)
        embedder = load_embedder(settings, name=config.embedder)
        assigner = CentroidTopicAssigner(
            embedder, taxonomy, threshold=config.threshold, margin=config.margin
        )
        labelling = LabelTopics(assigner, arbiter)
        done = asyncio.run(_run(EvaluateTopics(embedder, labelling), items, arbiter))
        report = measure_topics(
            config,
            items,
            done.predicted,
            arbitrated=done.arbitrated,
            errors=done.errors,
            cost_eur=done.cost_eur,
        )
    except DomainError as exc:
        raise _stop(exc) from None
    failures = check_bounds(report.metrics, bounds)
    _print(config.name, split.value, report, failures)
    if bounds and not failures:
        held = ", ".join(
            f"{name} "
            + " and ".join(
                part
                for part in (
                    None if bound.min is None else f"at least {bound.min}",
                    None if bound.max is None else f"at most {bound.max}",
                )
                if part
            )
            for name, bound in bounds.items()
        )
        typer.echo(f"bound met: {held}")
    method = labelling.method
    systems = {
        "method_version": method.version,
        "taxonomy_version": method.taxonomy_version,
        "embedding_model": method.embedding_model,
    }
    if method.arbiter is not None:
        systems |= {
            "arbiter_engine_version": method.arbiter.engine_version,
            "arbiter_prompt_version": method.arbiter.prompt_version,
        }
    folder = results if results is not None else root / "results"
    result = TopicsEvalResult(
        config=config,
        dataset=dataset.resolve().name,
        split=split.value,
        split_sha256=hashlib.sha256(split_file.read_bytes()).hexdigest(),
        git_revision=git_revision(Path.cwd(), ignore=folder),
        run_at=datetime.now(UTC),
        systems=systems,
        report=report,
    )
    path = write_result(folder, result)
    try:
        write_leaderboard(folder)
    except DomainError as exc:
        raise _stop(exc) from None
    typer.echo(f"written to {path}")
