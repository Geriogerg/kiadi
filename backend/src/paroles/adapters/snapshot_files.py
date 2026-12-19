# SPDX-License-Identifier: AGPL-3.0-or-later
"""The private copies of checked pages, in a folder (roadmap S21, ADR-0034 point 9).

Implements ``ports.snapshots.SnapshotStore``. A body is compressed into
``staging/<name>.gz`` while its contribution is checked; a decision that keeps it links it to
``kept/<sha256>.gz``, one file per content, whoever kept it first. A storage key is one of
these two shapes and nothing else: no name or key leads out of the folder. The folder is never
served (``PAROLES_SNAPSHOT_DIR``, ignored by git). ``paroles ops purge`` removes what no row
refers to any more, once a day old.
"""

import contextlib
import gzip
import hashlib
import os
import re
import tempfile
import zlib
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from paroles.domain.errors import CopyMissingError
from paroles.ports.snapshots import StagedCopy

STAGING = "staging"
KEPT = "kept"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
_KEY = re.compile(
    rf"(?:{STAGING}/(?P<name>[A-Za-z0-9][A-Za-z0-9_-]{{0,99}})|{KEPT}/[0-9a-f]{{64}})\.gz"
)
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class FilePurge:
    """What one purge removed, or would remove."""

    staged: int  # files set aside by an attempt that never ended
    kept: int  # kept copies no row refers to any more


class FileSnapshotStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def stage(self, body: bytes, *, name: str) -> StagedCopy:
        if not _NAME.fullmatch(name):
            raise ValueError("a copy set aside is named by letters, digits, '_' and '-'")
        key = f"{STAGING}/{name}.gz"
        self._write(self._path(key), gzip.compress(body, mtime=0))
        return StagedCopy(storage_key=key, sha256=hashlib.sha256(body).hexdigest())

    def keep(self, staged: StagedCopy) -> str:
        source = self._staged_path(staged)
        if not _SHA256.fullmatch(staged.sha256):
            raise ValueError("a kept copy is named by the sha256 of what it holds")
        key = f"{KEPT}/{staged.sha256}.gz"
        target = self._path(key)
        if target.exists():
            # Young again: the purge leaves a copy kept in the last day to the decision that
            # refers to it, not committed yet.
            os.utime(target)
            return key
        if hashlib.sha256(gzip.decompress(source.read_bytes())).hexdigest() != staged.sha256:
            raise ValueError("a kept copy is named by the sha256 of what it holds")
        target.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileExistsError):  # kept meanwhile by another decision
            os.link(source, target)
        return key

    def discard(self, staged: StagedCopy) -> None:
        self._staged_path(staged).unlink(missing_ok=True)

    def read(self, storage_key: str, *, sha256: str) -> bytes:
        if not storage_key.startswith(f"{KEPT}/"):
            raise ValueError("not the storage key of a kept copy")
        path = self._path(storage_key)
        try:
            body = gzip.decompress(path.read_bytes())
        except (FileNotFoundError, gzip.BadGzipFile, EOFError, zlib.error):
            raise CopyMissingError("the kept copy is gone or unreadable") from None
        if hashlib.sha256(body).hexdigest() != sha256:
            raise CopyMissingError("the kept copy is not the one its row names")
        return body

    def purge(
        self, *, referenced: Collection[str], before: datetime, dry_run: bool = False
    ) -> FilePurge:
        """Remove what was set aside before ``before`` (an attempt that never ended), and the
        kept copies last kept before ``before`` whose storage key is not ``referenced``; count
        them only on a ``dry_run``. A file of ``kept/`` this store did not name stays."""
        old = before.timestamp()
        staged = [path for path, modified in self._files(STAGING) if modified < old]
        kept = [
            path
            for path, modified in self._files(KEPT)
            if _KEY.fullmatch(f"{KEPT}/{path.name}")
            and f"{KEPT}/{path.name}" not in referenced
            and modified < old
        ]
        if not dry_run:
            for path in (*staged, *kept):
                path.unlink(missing_ok=True)
        return FilePurge(staged=len(staged), kept=len(kept))

    def _files(self, part: str) -> list[tuple[Path, float]]:
        """The files of ``part`` and when each was last written. A worker removes files of
        ``staging/`` meanwhile: one gone between the listing and the look at it is skipped."""
        folder = self._root / part
        if not folder.is_dir():
            return []
        found: list[tuple[Path, float]] = []
        for path in folder.iterdir():
            with contextlib.suppress(FileNotFoundError):
                if path.is_file():
                    found.append((path, path.stat().st_mtime))
        return found

    def _staged_path(self, staged: StagedCopy) -> Path:
        found = _KEY.fullmatch(staged.storage_key)
        if found is None or found.group("name") is None:
            raise ValueError("not the storage key of a copy set aside")
        return self._path(staged.storage_key)

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError("not a storage key of this folder")
        return self._root / key

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        """Write whole or not at all: a file appears only once complete."""
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".part")
        try:
            with os.fdopen(handle, "wb") as written:
                written.write(data)
            Path(temporary).replace(path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
