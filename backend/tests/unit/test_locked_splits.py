# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locked test splits stay as they were written (roadmap S08, docs/07-evaluation.md §7.1).

CI does not run the pre-commit hooks: this test is what stops a changed ``test.jsonl`` there.
"""

from pathlib import Path

import pytest

from paroles.adapters.eval_files import check_lock, write_split
from paroles.domain.eval_split import Split

DATASETS = Path(__file__).resolve().parents[3] / "evals" / "datasets"


def locked_folders() -> list[Path]:
    if not DATASETS.is_dir():
        return []
    return sorted(
        folder
        for folder in DATASETS.iterdir()
        if (folder / "test.jsonl").exists() or (folder / "LOCK.json").exists()
    )


# 18
@pytest.mark.parametrize("folder", locked_folders(), ids=lambda folder: folder.name)
def test_every_test_split_matches_its_lock(folder: Path) -> None:
    assert check_lock(folder) == []


def test_check_lock_finds_a_changed_or_unlocked_test_split(tmp_path: Path) -> None:
    write_split(
        tmp_path,
        Split(dev=(), test=(), dev_hypotheses=("v1-001",), test_hypotheses=()),
        seed=42,
        test_ratio=0.6,
    )
    assert check_lock(tmp_path) == []

    (tmp_path / "test.jsonl").write_text("{}\n", encoding="utf-8")
    assert any("SHA-256" in problem for problem in check_lock(tmp_path))

    (tmp_path / "LOCK.json").unlink()
    assert any("no LOCK.json" in problem for problem in check_lock(tmp_path))

    (tmp_path / "test.jsonl").unlink()
    (tmp_path / "LOCK.json").write_text('{"sha256": "0"}\n', encoding="utf-8")
    assert any("missing" in problem for problem in check_lock(tmp_path))
