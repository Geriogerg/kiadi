# SPDX-License-Identifier: AGPL-3.0-or-later
"""The private copies of the pages contributions are checked on (roadmap S21, ADR-0034 point 9):
set aside compressed while the checks run, kept once per content when the contribution is
published or held, never anywhere but in their folder. A fictional page only."""

import gzip
import hashlib
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from paroles.adapters.snapshot_files import FilePurge, FileSnapshotStore
from paroles.domain.errors import CopyMissingError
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


# S25-a19: a moderator reads the copy a contribution was checked on; the copy is read back as it
# was received, and only if it is the one the contribution's row names.
def test_a_kept_copy_is_read_back_as_it_was_received(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    kept = store.keep(store.stage(BODY, name="c-1"))

    assert store.read(kept, sha256=SHA) == BODY


def test_a_copy_gone_or_changed_is_missing(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    kept = store.keep(store.stage(BODY, name="c-1"))
    other = hashlib.sha256(b"une autre page").hexdigest()

    with pytest.raises(CopyMissingError):
        store.read(kept, sha256=other)  # the row names another content
    with pytest.raises(CopyMissingError):
        store.read(f"kept/{other}.gz", sha256=other)  # purged, or never kept
    (tmp_path / kept).write_bytes(gzip.compress(b"autre chose"))
    with pytest.raises(CopyMissingError):
        store.read(kept, sha256=SHA)  # changed on the disk
    (tmp_path / kept).write_bytes(b"pas du gzip")
    with pytest.raises(CopyMissingError):
        store.read(kept, sha256=SHA)


@pytest.mark.parametrize("key", ["staging/c-1.gz", "kept/../staging/c-1.gz", "/etc/passwd"])
def test_only_a_kept_copy_is_read(tmp_path: Path, key: str) -> None:
    store = FileSnapshotStore(tmp_path)
    store.stage(BODY, name="c-1")

    with pytest.raises(ValueError, match="storage key"):
        store.read(key, sha256=SHA)


DAY = 24 * 3600


def aged(path: Path, seconds: float) -> None:
    """Make ``path`` as old as ``seconds``."""
    then = time.time() - seconds
    os.utime(path, (then, then))


# The purge leaves alone a copy kept in the last day (ADR-0034 point 9): keeping a content again
# makes its copy young, so a decision that refers to it before the purge looks never loses it.
def test_keeping_a_content_again_makes_its_copy_young(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    kept = store.keep(store.stage(BODY, name="c-1"))
    aged(tmp_path / kept, 30 * DAY)

    store.keep(store.stage(BODY, name="c-2"))

    assert time.time() - (tmp_path / kept).stat().st_mtime < DAY


def copy_of(store: FileSnapshotStore, said: str, name: str) -> str:
    """A kept copy of a page saying ``said``, as a decision leaves it: no longer set aside."""
    staged = store.stage(f"<p>{said}</p>".encode(), name=name)
    kept = store.keep(staged)
    store.discard(staged)
    return kept


# ADR-0034 point 9: the purge removes what a worker stopped mid-way left set aside, and the kept
# copies no row refers to any more; each only once a day old, so that a decision not committed
# yet keeps its copy. It counts first, without removing anything, when asked to.
def test_the_purge_removes_old_copies_set_aside_and_old_kept_copies_nothing_refers_to(
    tmp_path: Path,
) -> None:
    store = FileSnapshotStore(tmp_path)
    left = store.stage(BODY, name="c-1")
    working = store.stage(BODY, name="c-2")
    half_written = tmp_path / "staging" / "tmp-c-3.part"
    half_written.write_bytes(b"\x1f\x8b")
    referred = copy_of(store, "Une page qu'une ligne désigne.", "c-4")
    forgotten = copy_of(store, "Une page que rien ne désigne plus.", "c-5")
    just_kept = copy_of(store, "Une page gardée à l'instant.", "c-6")
    stranger = tmp_path / "kept" / "notes.txt"
    stranger.write_text("pas une copie")
    for old in (tmp_path / left.storage_key, half_written, stranger):
        aged(old, 2 * DAY)
    for old in (referred, forgotten):
        aged(tmp_path / old, 2 * DAY)
    everything = sorted(tmp_path.rglob("*"))
    before = datetime.now(UTC) - timedelta(days=1)

    counted = store.purge(referenced={referred}, before=before, dry_run=True)
    assert sorted(tmp_path.rglob("*")) == everything
    purged = store.purge(referenced={referred}, before=before)

    assert counted == purged == FilePurge(staged=2, kept=1)
    assert not (tmp_path / left.storage_key).exists()
    assert not half_written.exists()
    assert not (tmp_path / forgotten).exists()
    for stays in (working.storage_key, referred, just_kept):
        assert (tmp_path / stays).exists(), stays
    assert stranger.exists()


def test_a_folder_not_made_yet_has_nothing_to_purge(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path / "snapshots")

    assert store.purge(referenced=(), before=datetime.now(UTC)) == FilePurge(staged=0, kept=0)


# A worker keeps writing and removing files in staging/ (a copy discarded after each decision,
# the temporary file of a write renamed away): a file gone between the listing of the folder and
# the look at its age is skipped, and the purge goes on with the others.
def test_a_file_removed_while_the_purge_lists_the_folder_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FileSnapshotStore(tmp_path)
    left = store.stage(BODY, name="c-1")
    vanishing = store.stage(BODY, name="c-2")
    for old in (left, vanishing):
        aged(tmp_path / old.storage_key, 2 * DAY)
    listed = Path.is_file

    def listed_then_discarded(path: Path) -> bool:
        found = listed(path)
        if path.name == "c-2.gz":
            store.discard(vanishing)  # by the worker, right after the listing
        return found

    monkeypatch.setattr(Path, "is_file", listed_then_discarded)

    purged = store.purge(referenced=(), before=datetime.now(UTC) - timedelta(days=1))

    assert purged == FilePurge(staged=1, kept=0)
    assert sorted(tmp_path.rglob("*.gz")) == []
