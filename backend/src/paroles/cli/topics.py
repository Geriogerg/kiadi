# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles topics …`: the themes of passages (roadmap S14, ADR-0025)."""

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.mistral_topics import mistral_topics
from paroles.adapters.sources.registry_files import TOPICS_FILE, load_topics
from paroles.application.assign_topics import AssignReport, AssignTopics
from paroles.application.label_topics import LabelTopics
from paroles.domain.errors import ConfigurationError, DomainError, RegistryError
from paroles.domain.topics import Taxonomy
from paroles.ports.topics import TopicArbiter
from paroles.settings import EmbedderName, EmbeddingDevice, Settings, get_settings

topics_app = typer.Typer(no_args_is_help=True, help="The themes of passages (S14).")


@topics_app.callback()
def main() -> None:
    """The themes of passages (S14)."""


async def _assign(
    settings: Settings,
    labelling: LabelTopics,
    arbiter: TopicArbiter | None,
    *,
    batch: int,
    budget_eur: float | None,
) -> AssignReport:
    engine = create_engine(settings)
    try:
        session_factory = create_session_factory(engine)
        assign = AssignTopics(
            lambda: SqlUnitOfWork(session_factory),
            labelling,
            batch_size=batch,
            budget_eur=budget_eur,
        )
        return await assign.run()
    finally:
        if arbiter is not None:
            await arbiter.aclose()
        await engine.dispose()


@topics_app.command("assign")
def assign(
    *,
    directory: Annotated[
        Path | None,
        typer.Option(
            "--dir", help="Folder of topics.yaml (default: the registry of the settings)."
        ),
    ] = None,
    model: Annotated[
        EmbedderName | None,
        typer.Option("--model", help="Embedding model (default: PAROLES_EMBEDDER)."),
    ] = None,
    device: Annotated[
        EmbeddingDevice | None,
        typer.Option("--device", help="Where the model runs (default: PAROLES_EMBEDDING_DEVICE)."),
    ] = None,
    threshold: Annotated[
        float | None,
        typer.Option("--threshold", min=-1, max=1, help="Cosine from which a passage has a theme."),
    ] = None,
    arbitrate: Annotated[
        bool,
        typer.Option(
            "--arbitrate", help="Ask Mistral for the themes close to the threshold (paid)."
        ),
    ] = False,
    margin: Annotated[
        float | None,
        typer.Option("--margin", min=0.001, max=1, help="With --arbitrate: how close is close."),
    ] = None,
    budget_eur: Annotated[
        float | None,
        typer.Option("--budget-eur", min=0, help="With --arbitrate: the most this run may cost."),
    ] = None,
    batch: Annotated[int, typer.Option("--batch", min=1, help="Passages per transaction.")] = 200,
) -> None:
    """Give its themes to every public passage the method has not examined yet.

    Run again, it continues where it stopped; after a change of the taxonomy, of the threshold
    or of the model, every passage is examined again. The model only embeds the definitions and
    examples of topics.yaml: passages are compared through their stored vectors.
    """
    settings = get_settings()
    folder = directory or settings.registry_dir
    arbiter: TopicArbiter | None = None
    try:
        taxonomy = Taxonomy(load_topics(folder / TOPICS_FILE))
        if arbitrate and budget_eur is None:
            raise ConfigurationError(
                "--arbitrate calls Mistral, which is paid: give --budget-eur, the most this "
                "run may cost"
            )
        if arbitrate:
            arbiter = mistral_topics(settings)
        embedder = load_embedder(settings, name=model, device=device)
        assigner = CentroidTopicAssigner(
            embedder,
            taxonomy,
            threshold=settings.topic_threshold if threshold is None else threshold,
            margin=(settings.topic_margin if margin is None else margin) if arbitrate else 0.0,
        )
        labelling = LabelTopics(assigner, arbiter)
        method = labelling.method
        typer.echo(
            f"method {method.version}: {len(taxonomy.topics)} topics (taxonomy "
            f"{method.taxonomy_version}), threshold {method.threshold:g}, vectors of "
            f"{method.embedding_model}"
        )
        if method.arbiter is not None:
            typer.echo(
                f"arbiter {method.arbiter.engine_version} ({method.arbiter.prompt_version}), "
                f"margin {method.margin:g}, at most {budget_eur:g} €"
            )
        report = asyncio.run(
            _assign(settings, labelling, arbiter, batch=batch, budget_eur=budget_eur)
        )
    except RegistryError as exc:
        for issue in exc.issues:
            typer.echo(str(issue), err=True)
        raise typer.Exit(code=1) from None
    except DomainError as exc:
        typer.echo(f"Themes not assigned: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(
        f"{report.passages} passages examined, {report.labelled} with a theme, "
        f"{report.labels} labels"
    )
    if report.arbitrated:
        typer.echo(
            f"{report.arbitrated} passages arbitrated ({report.errors} left to the threshold "
            f"after an error), {report.cost_eur:.4f} € spent"
        )
    if report.stopped_by_budget:
        typer.echo("Stopped at the budget of the run: run again to examine the passages left.")
