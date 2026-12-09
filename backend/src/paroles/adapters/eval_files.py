# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of an evaluation set folder, ``evals/datasets/<version>/`` (roadmap S08).

``test.jsonl`` is locked once written: ``LOCK.json`` records its SHA-256, the seed and the
hypotheses of each split, and :func:`check_lock` finds a test split that no longer matches.
"""

import hashlib
import json
import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from pydantic import BaseModel

from paroles.domain.errors import ConflictError
from paroles.domain.eval_set import Hypothesis, check_unique_ids, dump_jsonl, parse_jsonl
from paroles.domain.eval_split import Split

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
    lock = {
        "locked": TEST,
        "sha256": hashlib.sha256(content).hexdigest(),
        "items": len(test),
        "taxonomy_version": taxonomy_version,
        "topics": list(topics),
    }
    with (folder / LOCK).open("x", encoding="utf-8", newline="\n") as sink:
        sink.write(json.dumps(lock, ensure_ascii=False, indent=2) + "\n")
