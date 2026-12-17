# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files of the evaluations (roadmap S09, S10, S14, S21, docs/07-evaluation.md §7.4).

- ``evals/configs/<name>.yaml`` (retrieval), ``evals/configs/stance/<name>.yaml``,
  ``evals/configs/topics/<name>.yaml`` and ``evals/configs/verification/<name>.yaml``: one
  system to evaluate; its name is the file's.
- ``evals/results/<YYYY-MM-DD>_<revision>_<dataset>-<split>_<config>.json``: one run; a run
  of another split or dataset never replaces it.
- ``evals/results/LEADERBOARD.md``: regenerated from every result.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from paroles.domain.eval_leaderboard import Result, render_leaderboard
from paroles.domain.eval_retrieval import RetrievalConfig, RetrievalResult
from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_stance import Bound, StanceConfig, StanceEvalResult
from paroles.domain.eval_topics import TopicsConfig, TopicsEvalResult
from paroles.domain.eval_verification import VerificationConfig, VerificationEvalResult

LEADERBOARD = "LEADERBOARD.md"


def _reasons(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or 'file'}: {error['msg']}"
        for error in exc.errors()
    )


_THRESHOLDS: TypeAdapter[dict[str, dict[str, Bound]]] = TypeAdapter(dict[str, dict[str, Bound]])
_RESULT: TypeAdapter[Result] = TypeAdapter(
    Annotated[
        RetrievalResult | StanceEvalResult | TopicsEvalResult | VerificationEvalResult,
        Field(discriminator="task"),
    ]
)


def read_retrieval_config(path: Path) -> RetrievalConfig:
    """The retrieval config of a YAML file, named after the file.

    Raises:
        EvalSetError: Naming the file, and every bad key if any.
    """
    return _read_config(path, RetrievalConfig)


def read_stance_config(path: Path) -> StanceConfig:
    """The stance config of a YAML file, named after the file.

    Raises:
        EvalSetError: Naming the file, and every bad key if any.
    """
    return _read_config(path, StanceConfig)


def read_topics_config(path: Path) -> TopicsConfig:
    """The topics config of a YAML file (``evals/configs/topics/``), named after the file.

    Raises:
        EvalSetError: Naming the file, and every bad key if any.
    """
    return _read_config(path, TopicsConfig)


def read_verification_config(path: Path) -> VerificationConfig:
    """The verification config of a YAML file (``evals/configs/verification/``), named after
    the file.

    Raises:
        EvalSetError: Naming the file, and every bad key if any.
    """
    return _read_config(path, VerificationConfig)


def read_thresholds(path: Path) -> dict[str, dict[str, Bound]]:
    """The bounds of ``evals/thresholds.yaml``: per gate (``stance``…), per figure.

    Raises:
        EvalSetError: Naming the file, and every bad bound if any.
    """
    try:
        return _THRESHOLDS.validate_python(_read_mapping(path, "thresholds"))
    except ValidationError as exc:
        raise EvalSetError(f"{path}: {_reasons(exc)}") from None


def _read_mapping(path: Path, what: str) -> dict[str, Any]:
    try:
        content: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalSetError(f"{path}: cannot read the {what} ({exc})") from None
    if not isinstance(content, dict):
        raise EvalSetError(f"{path}: the {what} file is a mapping of keys to values")
    return content


def _read_config[C: BaseModel](path: Path, model: type[C]) -> C:
    content = _read_mapping(path, "config")
    if "name" in content:
        raise EvalSetError(f"{path}: no name key, the file name ({path.stem}) is the name")
    try:
        return model.model_validate({"name": path.stem, **content})
    except ValidationError as exc:
        raise EvalSetError(f"{path}: {_reasons(exc)}") from None


def result_file_name(result: Result) -> str:
    day = result.run_at.date().isoformat()
    measured = f"{result.dataset}-{result.split}"
    return f"{day}_{result.git_revision}_{measured}_{result.config.name}.json"


def _write_text(path: Path, content: str) -> None:
    """Replace the file at once: a reader never sees half of it."""
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(content, encoding="utf-8", newline="\n")
    os.replace(partial, path)


def write_result(folder: Path, result: Result) -> Path:
    """Write one run to ``folder``; a rerun (same config, split, day, revision) replaces it."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / result_file_name(result)
    payload = result.model_dump(mode="json")
    _write_text(path, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    return path


def read_results(folder: Path) -> dict[str, Result]:
    """Every result of ``folder``, of either task, by file name; none if there is no folder.

    Raises:
        EvalSetError: Naming every malformed result file.
    """
    results: dict[str, Result] = {}
    errors: list[str] = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            results[path.name] = _RESULT.validate_json(path.read_bytes())
        except ValidationError as exc:
            errors.append(f"{path.name}: {_reasons(exc)}")
    if errors:
        raise EvalSetError("\n".join(errors))
    return results


def write_leaderboard(folder: Path) -> Path:
    """Regenerate ``LEADERBOARD.md`` from the results of ``folder``.

    Raises:
        EvalSetError: If a result file is malformed; the leaderboard is left as it was.
    """
    page = render_leaderboard(read_results(folder))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LEADERBOARD
    _write_text(path, page)
    return path


def git_revision(repository: Path, *, ignore: Path | None = None) -> str:
    """The short commit of ``repository``, ``-dirty`` if tracked files changed since.

    Changes under ``ignore`` do not count: the results folder, whose leaderboard every run
    rewrites, would otherwise mark every run after the first as dirty. ``unknown`` outside a
    repository or without git: a result still records that it cannot be traced to a commit.
    """

    def git(*args: str) -> str:
        done = subprocess.run(  # noqa: S603 (fixed arguments)
            ["git", "-C", str(repository), *args],  # noqa: S607 (git from PATH)
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    try:
        revision = git("rev-parse", "--short=7", "HEAD")
        paths = [":(top)"]
        if ignore is not None:
            top = Path(git("rev-parse", "--show-toplevel")).resolve()
            inside = ignore.resolve()
            if inside.is_relative_to(top) and inside != top:
                paths.append(f":(top,exclude){inside.relative_to(top).as_posix()}")
        changed = git("status", "--porcelain", "--untracked-files=no", "--", *paths)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{revision}-dirty" if changed else revision
