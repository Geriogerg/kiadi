# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of an evaluation set folder, ``evals/datasets/<version>/`` (roadmap S08).

``test.jsonl`` is locked once written: ``LOCK.json`` records its SHA-256, the seed and the
hypotheses of each split, and :func:`check_lock` finds a test split that no longer matches.
"""

import hashlib
import json
import os
from collections.abc import Iterable, Sequence
from html.parser import HTMLParser
from pathlib import Path

from pydantic import BaseModel, ValidationError

from paroles.domain.errors import ConflictError
from paroles.domain.eval_set import (
    EvalSetError,
    Hypothesis,
    check_unique_ids,
    dump_jsonl,
    parse_jsonl,
)
from paroles.domain.eval_split import Split
from paroles.domain.eval_verification import PageMeta, VerificationPage

HYPOTHESES = "hypotheses.jsonl"
ITEMS = "items.jsonl"
QRELS = "qrels.jsonl"
ORIGINS = "origins.jsonl"
DEV = "dev.jsonl"
TEST = "test.jsonl"
LOCK = "LOCK.json"


def read_jsonl[M: BaseModel](path: Path, model: type[M]) -> list[M]:
    """Every record of a file; an absent file holds none.

    Raises:
        EvalSetError: Naming each malformed line.
    """
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as lines:
        return parse_jsonl(lines, model, source=path.name)


def read_hypotheses(path: Path) -> list[Hypothesis]:
    """The hypotheses of a set, each ID once.

    Raises:
        EvalSetError: If a line is malformed or an ID is given twice.
    """
    hypotheses = read_jsonl(path, Hypothesis)
    check_unique_ids(hypotheses)
    return hypotheses


def write_jsonl(path: Path, records: Iterable[BaseModel]) -> None:
    """Replace the file at once: a reader never sees half of it."""
    partial = path.with_name(f".{path.name}.partial")
    with partial.open("w", encoding="utf-8", newline="\n") as sink:
        sink.writelines(dump_jsonl(records))
    os.replace(partial, path)


def append_jsonl(path: Path, records: Iterable[BaseModel]) -> None:
    """Add records at the end of the file: what it holds is never rewritten."""
    with path.open("a", encoding="utf-8", newline="\n") as sink:
        sink.writelines(dump_jsonl(records))


def write_split(folder: Path, split: Split, *, seed: int, test_ratio: float) -> None:
    """Write dev.jsonl, test.jsonl and LOCK.json.

    Raises:
        ConflictError: If the folder already holds a test split or a lock: a test split is
            written once. A new split goes to a new version of the set.
    """
    for name in (TEST, LOCK):
        if (folder / name).exists():
            raise ConflictError(
                f"{folder / name} exists: the test split is locked. "
                "Make a new version of the set instead (docs/07-evaluation.md)"
            )
    write_jsonl(folder / DEV, split.dev)
    test = "".join(dump_jsonl(split.test)).encode()
    with (folder / TEST).open("xb") as sink:  # never over an existing file
        sink.write(test)
    lock = {
        "locked": TEST,
        "sha256": hashlib.sha256(test).hexdigest(),
        "items": len(split.test),
        "seed": seed,
        "test_ratio": test_ratio,
        "dev_hypotheses": list(split.dev_hypotheses),
        "test_hypotheses": list(split.test_hypotheses),
    }
    with (folder / LOCK).open("x", encoding="utf-8", newline="\n") as sink:
        sink.write(json.dumps(lock, ensure_ascii=False, indent=2) + "\n")


def check_lock(folder: Path) -> list[str]:
    """What is wrong with the locked test split of a folder; empty if it is intact."""
    test, lock = folder / TEST, folder / LOCK
    if not lock.exists():
        return [f"{test} has no LOCK.json: it was not written by `paroles eval split`"]
    if not test.exists():
        return [f"{test} is missing, but {lock} locks it"]
    try:
        expected = json.loads(lock.read_text(encoding="utf-8"))["sha256"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return [f"{lock} is malformed"]
    actual = hashlib.sha256(test.read_bytes()).hexdigest()
    if actual != expected:
        return [f"{test} changed since it was locked: SHA-256 {actual}, {lock} says {expected}"]
    return []


SAMPLE = "sample.jsonl"


def write_locked_halves(
    folder: Path, dev: Sequence[BaseModel], test: Sequence[BaseModel], **lock: object
) -> None:
    """Write dev.jsonl, test.jsonl and LOCK.json, which records the SHA-256 of the test half
    and ``lock``'s fields.

    Raises:
        ConflictError: If the folder already holds a test half or a lock: it is written once.
    """
    for name in (TEST, LOCK):
        if (folder / name).exists():
            raise ConflictError(
                f"{folder / name} exists: the test half is locked. "
                "Make a new version of the set instead (docs/07-evaluation.md)"
            )
    write_jsonl(folder / DEV, dev)
    content = "".join(dump_jsonl(test)).encode()
    with (folder / TEST).open("xb") as sink:  # never over an existing file
        sink.write(content)
    record = {
        "locked": TEST,
        "sha256": hashlib.sha256(content).hexdigest(),
        "items": len(test),
        **lock,
    }
    with (folder / LOCK).open("x", encoding="utf-8", newline="\n") as sink:
        sink.write(json.dumps(record, ensure_ascii=False, indent=2) + "\n")


def write_topic_halves(
    folder: Path,
    dev: Sequence[BaseModel],
    test: Sequence[BaseModel],
    *,
    taxonomy_version: str,
    topics: Sequence[str],
) -> None:
    """Write dev.jsonl, test.jsonl and LOCK.json of a set of annotated themes (roadmap S14).

    Raises:
        ConflictError: If the folder already holds a test half or a lock: it is written once.
    """
    write_locked_halves(folder, dev, test, taxonomy_version=taxonomy_version, topics=list(topics))


PAGES = "pages"


def read_verification_pages(folder: Path) -> list[VerificationPage]:
    """The pages of a verification set as written: ``pages/<page_id>.json`` and its
    ``<page_id>.html``, by page ID (roadmap S21).

    Raises:
        EvalSetError: Naming every malformed page, every page without its HTML and every
            description named after another page.
    """
    pages: list[VerificationPage] = []
    errors: list[str] = []
    for path in sorted((folder / PAGES).glob("*.json")):
        try:
            meta = PageMeta.model_validate_json(path.read_bytes())
        except ValidationError as exc:
            reasons = "; ".join(
                f"{'.'.join(str(part) for part in error['loc']) or 'file'}: {error['msg']}"
                for error in exc.errors()
            )
            errors.append(f"{path.name}: {reasons}")
            continue
        if meta.page_id != path.stem:
            errors.append(f"{path.name} describes the page {meta.page_id}")
            continue
        html = path.with_suffix(".html")
        if not html.is_file():
            errors.append(f"{path.name} has no {html.name}")
            continue
        pages.append(VerificationPage(**meta.model_dump(), html=html.read_text(encoding="utf-8")))
    if errors:
        raise EvalSetError("\n".join(errors))
    return pages


class _Text(HTMLParser):
    _HIDDEN = frozenset({"script", "style", "template", "head"})
    _BREAKS = frozenset(
        {"p", "div", "br", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td"}
        | {"article", "section", "header", "footer", "nav", "aside", "dd", "dt", "figcaption"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self._hidden += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def visible_text(html: str) -> str:
    """Everything a reader of the page could see, comments and embedded posts included: the
    text of every element but scripts, styles and the head. For checking a set, never for
    verifying a quote (the checks read the article, ADR-0034)."""
    parser = _Text()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)
