# SPDX-License-Identifier: AGPL-3.0-or-later
"""The private copies of the pages contributions are checked on (roadmap S21, ADR-0034 point 9):
set aside compressed while the checks run, kept once per content when the contribution is
published or held, never anywhere but in their folder. A fictional page only."""

import gzip
import hashlib
from pathlib import Path

import pytest

from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.ports.snapshots import StagedCopy

BODY = "<html><body><p>Une page fictive, reçue telle quelle.</p></body></html>".encode()
SHA = hashlib.sha256(BODY).hexdigest()


def test_a_body_is_set_aside_compressed_then_kept_once_per_content(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)

    first = store.stage(BODY, name="0190aaaa-0000-7000-8000-000000000001-1")
    again = store.stage(BODY, name="0190aaaa-0000-7000-8000-000000000002-1")
    kept = store.keep(first)
    kept_again = store.keep(again)

    assert first == StagedCopy("staging/0190aaaa-0000-7000-8000-000000000001-1.gz", SHA)
    assert kept == kept_again == f"kept/{SHA}.gz"
    assert gzip.decompress((tmp_path / kept).read_bytes()) == BODY
    assert [path.name for path in (tmp_path / "kept").iterdir()] == [f"{SHA}.gz"]


def test_a_copy_set_aside_is_removed_and_a_kept_one_stays(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    staged = store.stage(BODY, name="c-1")
    kept = store.keep(staged)

    store.discard(staged)
    store.discard(staged)  # gone already: nothing happens

    assert not (tmp_path / staged.storage_key).exists()
    assert gzip.decompress((tmp_path / kept).read_bytes()) == BODY


@pytest.mark.parametrize("name", ["../escape", "a/b", "", ".", "x" * 200, "c-1.gz"])
def test_a_name_never_leaves_the_folder(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="name"):
        FileSnapshotStore(tmp_path / "snapshots").stage(BODY, name=name)
    assert not any(tmp_path.rglob("*.gz"))


@pytest.mark.parametrize(
    "key",
    ["staging/../../outside.gz", "/etc/passwd", "kept/../staging/c-1.gz", "staging/c-1", "other"],
)
def test_a_storage_key_never_leaves_the_folder(tmp_path: Path, key: str) -> None:
    store = FileSnapshotStore(tmp_path / "snapshots")
    with pytest.raises(ValueError, match="storage key"):
        store.keep(StagedCopy(key, SHA))
    with pytest.raises(ValueError, match="storage key"):
        store.discard(StagedCopy(key, SHA))


def test_a_kept_copy_is_named_by_the_digest_of_what_it_holds(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    staged = store.stage(BODY, name="c-1")

    with pytest.raises(ValueError, match="sha256"):
        store.keep(StagedCopy(staged.storage_key, "0" * 64))
