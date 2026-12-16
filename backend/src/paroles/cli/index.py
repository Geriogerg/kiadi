# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles index …`: the vectors of passages (roadmap S07, ADR-0013).

``embed`` goes from the database to the database. On a machine with a GPU, the other three
carry the work through files (``docs/ops/gpu-batch.md``): ``export-texts`` on the server,
``embed-file`` on the GPU machine, ``import-vectors`` back on the server.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.db.models import EMBEDDING_DIMENSIONS
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.adapters.ml.rerankers import load_reranker
from paroles.adapters.vector_files import read_texts, read_vectors, text_line, vector_line
from paroles.application.embed_passages import EmbedPassages
from paroles.application.embed_texts import embed_texts
from paroles.application.embedding_files import ImportVectors, texts_to_embed
from paroles.application.search_passages import SearchPassages
from paroles.domain.entities import Statement
from paroles.domain.enums import SourceKind
from paroles.domain.errors import ConflictError, DomainError, NotFoundError
from paroles.domain.ids import PassageId
from paroles.domain.search import SearchFilters, SearchHit
from paroles.domain.stance import StanceInput
from paroles.ports.repositories import UnitOfWork
from paroles.ports.reranker import Reranker
from paroles.ports.search import Embedder, Vector
from paroles.settings import EmbedderName, EmbeddingDevice, Settings, get_settings

index_app = typer.Typer(no_args_is_help=True, help="The vectors of passages (S07).")

ModelOption = Annotated[
    EmbedderName | None,
    typer.Option("--model", help="Embedding model (default: PAROLES_EMBEDDER)."),
]
DeviceOption = Annotated[
    EmbeddingDevice | None,
    typer.Option(
        "--device",
        help="Where the model runs; auto picks a GPU if any (default: PAROLES_EMBEDDING_DEVICE).",
    ),
]
BatchOption = Annotated[int, typer.Option("--batch", min=1, help="Passages embedded at once.")]
ReplaceOption = Annotated[
    bool,
    typer.Option(
        "--replace",
        help="If the index holds vectors of another model, clear them all first (audited).",
    ),
]


def _stop(exc: DomainError) -> typer.Exit:
    typer.echo(f"Embedding stopped: {exc}", err=True)
    return typer.Exit(code=1)


async def _with_database[T](
    settings: Settings, work: Callable[[Callable[[], UnitOfWork]], Awaitable[T]]
) -> T:
    engine = create_engine(settings)
    try:
        return await work(lambda: SqlUnitOfWork(create_session_factory(engine)))
    finally:
        await engine.dispose()


@index_app.command("warm-up")
def warm_up() -> None:
    """Load every model the settings name and run each once (roadmap S17, S32).

    The image runs it when it is built: the weights are then in its cache, the server runs
    without the Hugging Face Hub (HF_HUB_OFFLINE=1), and a missing weight stops the build
    instead of the first search. The NLI model is loaded when it classifies the passages.
    """
    settings = get_settings()
    embedder = load_embedder(settings)
    embedder.embed_query("Échauffement du modèle.")
    typer.echo(f"Embedder ready: {embedder.model_id}")
    reranker = load_reranker(settings)
    if reranker is not None:
        reranker.score("Échauffement du modèle.", ["Un passage."])
        typer.echo(f"Reranker ready: {reranker.model_id}")
    if settings.stance_engine == "nli":
        nli = NliStanceClassifier(revision=settings.nli_revision, device=settings.nli_device)
        asyncio.run(nli.classify("Le modèle est prêt.", StanceInput(text="Le modèle est prêt.")))
        typer.echo(f"Stance model ready: {nli.engine_version}")


@index_app.command("embed")
def embed(
    *,
    model: ModelOption = None,
    device: DeviceOption = None,
    batch: BatchOption = 64,
    replace: ReplaceOption = False,
) -> None:
    """Give a vector to every public passage that has none, batch after batch.

    Run again, it continues where it stopped.
    """
    settings = get_settings()
    try:
        embedder = load_embedder(settings, name=model, device=device)
        report = asyncio.run(
            _with_database(
                settings,
                lambda uow: EmbedPassages(uow, embedder, batch_size=batch).run(replace=replace),
            )
        )
    except DomainError as exc:
        raise _stop(exc) from None
    cleared = f"vectors of {report.replaced_model} cleared; " if report.replaced_model else ""
    typer.echo(f"{cleared}{report.passages} passages embedded with {embedder.model_id}")


def _written(out: Path, dimensions: int) -> tuple[set[PassageId], str | None]:
    """The passages a file of vectors already holds, and their model."""
    if not out.exists():
        return set(), None
    done: set[PassageId] = set()
    model_id: str | None = None
    with out.open(encoding="utf-8") as lines:
        for line in read_vectors(lines, dimensions=dimensions):  # one model, checked
            done.add(line.passage_id)
            model_id = line.model_id
    return done, model_id


@index_app.command("embed-file")
def embed_file(
    texts: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="File of export-texts.")
    ],
    *,
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="File of vectors.")],
    model: ModelOption = None,
    device: DeviceOption = None,
    batch: BatchOption = 64,
) -> None:
    """Embed a file of texts into a file of vectors, without the database.

    The vectors are appended to OUT: run again, it embeds only the passages OUT does not hold.
    """
    try:
        embedder = load_embedder(get_settings(), name=model, device=device)
        done, written_model = _written(out, embedder.dimensions)
        if written_model not in (None, embedder.model_id):
            raise ConflictError(
                f"{out} holds vectors of {written_model}, not of {embedder.model_id}: "
                "write them to another file"
            )
        embedded = 0
        with texts.open(encoding="utf-8") as source, out.open("a", encoding="utf-8") as sink:
            batches = embed_texts(embedder, read_texts(source), skip=done, batch_size=batch)
            for vectors in batches:
                sink.writelines(vector_line(pid, embedder.model_id, v) for pid, v in vectors)
                sink.flush()
                embedded += len(vectors)
    except DomainError as exc:
        raise _stop(exc) from None
    typer.echo(f"{embedded} passages embedded, {len(done)} already in {out}")


@index_app.command("export-texts")
def export_texts(
    *,
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="File of texts to write.")],
) -> None:
    """Write the public passages that have no vector to a file, for embed-file elsewhere."""

    async def export(uow_factory: Callable[[], UnitOfWork]) -> int:
        written = 0
        with out.open("w", encoding="utf-8") as sink:
            async for page in texts_to_embed(uow_factory):
                sink.writelines(text_line(passage_id, text) for passage_id, text in page)
                written += len(page)
        return written

    try:
        written = asyncio.run(_with_database(get_settings(), export))
    except DomainError as exc:
        raise _stop(exc) from None
    typer.echo(f"{written} passages to embed written to {out}")


@index_app.command("import-vectors")
def import_vectors(
    vectors: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="File of embed-file.")
    ],
    *,
    replace: ReplaceOption = False,
) -> None:
    """Store the vectors of a file made by embed-file.

    The whole file is read first: a malformed line stops the import before anything is written.
    Passages unknown (cut again since the export), no longer public or already embedded are
    skipped.
    """

    def lines() -> Iterator[tuple[PassageId, Vector]]:
        with vectors.open(encoding="utf-8") as source:
            for line in read_vectors(source, dimensions=EMBEDDING_DIMENSIONS):
                yield line.passage_id, line.vector

    try:
        with vectors.open(encoding="utf-8") as source:
            first = next(read_vectors(source, dimensions=EMBEDDING_DIMENSIONS), None)
            model_id = None if first is None else first.model_id
        if model_id is None:
            typer.echo(f"{vectors} holds no vector")
            return
        for _ in lines():  # the whole file, checked before any write
            pass
        report = asyncio.run(
            _with_database(
                get_settings(),
                lambda uow: ImportVectors(uow).run(
                    model_id, lines(), dimensions=EMBEDDING_DIMENSIONS, replace=replace
                ),
            )
        )
    except DomainError as exc:
        raise _stop(exc) from None
    cleared = f"vectors of {report.replaced_model} cleared; " if report.replaced_model else ""
    typer.echo(f"{cleared}{report.stored} vectors of {model_id} stored, {report.skipped} skipped")


Found = tuple[SearchHit, Statement, str]


async def _search(
    uow_factory: Callable[[], UnitOfWork],
    embedder: Embedder,
    qid: str,
    hypothesis: str,
    *,
    filters: SearchFilters,
    limit: int,
    reranker: Reranker | None = None,
) -> list[Found]:
    async with uow_factory() as uow:
        person = await uow.persons.get_by_wikidata_qid(qid)
    if person is None:
        raise NotFoundError(f"no person with Wikidata ID {qid}")
    search = SearchPassages(uow_factory, embedder, reranker=reranker)
    hits = await search.run(person.id, hypothesis, filters, limit=limit)
    found: list[Found] = []
    async with uow_factory() as uow:
        for hit in hits:
            statement = await uow.statements.get_public(hit.passage.statement_id)
            if statement is None:  # hidden since the search
                continue
            source = await uow.sources.get(statement.source_id)
            found.append((hit, statement, "" if source is None else source.canonical_url))
    return found


def search_passages(
    person: Annotated[str, typer.Argument(help="Wikidata ID of the person (Q…).")],
    hypothesis: Annotated[str, typer.Argument(help="What to look for in their words.")],
    *,
    limit: Annotated[int, typer.Option("--limit", min=1, max=100, help="Passages shown.")] = 10,
    spoken_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=["%Y-%m-%d"], help="Spoken on or after this day (UTC)."),
    ] = None,
    spoken_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=["%Y-%m-%d"], help="Spoken on or before this day (UTC)."),
    ] = None,
    source_kinds: Annotated[
        list[SourceKind] | None, typer.Option("--source-kind", help="Only these kinds of source.")
    ] = None,
    include_unverifiable: Annotated[
        bool, typer.Option("--include-unverifiable", help="Also public unverifiable content.")
    ] = False,
    reranker_name: Annotated[
        str | None,
        typer.Option(
            "--reranker",
            help="Rerank the top 50: bge-reranker-v2-m3, qwen3-reranker-0.6b or none "
            "(default: PAROLES_RERANKER).",
        ),
    ] = None,
) -> None:
    """Search the passages of a person, by full text and by vector, best first (S07, S09)."""
    settings = get_settings()
    try:
        filters = SearchFilters(
            include_unverifiable=include_unverifiable,
            spoken_from=None if spoken_from is None else spoken_from.date(),
            spoken_to=None if spoken_to is None else spoken_to.date(),
            source_kinds=frozenset(source_kinds or ()),
        )
        embedder = load_embedder(settings)
        reranker = load_reranker(settings, name=reranker_name)
        found = asyncio.run(
            _with_database(
                settings,
                lambda uow: _search(
                    uow,
                    embedder,
                    person,
                    hypothesis,
                    filters=filters,
                    limit=limit,
                    reranker=reranker,
                ),
            )
        )
    except DomainError as exc:
        typer.echo(f"Search stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if not found:
        typer.echo("No passage found")
    for rank, (hit, statement, url) in enumerate(found, start=1):
        ranks = f"full text {hit.lexical_rank or '-'}, vector {hit.semantic_rank or '-'}"
        if hit.rerank_score is not None:
            ranks += f", rerank {hit.rerank_score:.3f}"
        spoken = statement.spoken_display() or "undated"
        typer.echo(
            f"{rank}. {hit.score:.4f} ({ranks}) · {spoken} · {url} · statement {statement.id}"
        )
        typer.echo(f"   {' '.join(hit.passage.text.split())}")
