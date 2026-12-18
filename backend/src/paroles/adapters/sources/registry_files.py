# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read and validate the registry files (``data/registry/*.yaml``).

Every problem is reported with its file, its entry and its field, and all problems of a file
are reported together, so a contributor fixes the file in one pass.
"""

from collections.abc import Callable, Iterable
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from paroles.domain.errors import RegistryError, RegistryIssue
from paroles.domain.registry import RegistryPerson, RegistryPublisher, RegistryTopic

PERSONS_FILE = "persons.yaml"
PUBLISHERS_FILE = "publishers.yaml"
TOPICS_FILE = "topics.yaml"


def load_persons(path: Path) -> tuple[RegistryPerson, ...]:
    """Return the persons of ``persons.yaml``; raise ``RegistryError`` listing every problem.

    A checked X account belongs to one person only (case ignored, as X compares them).
    """
    return _load(
        path,
        key="persons",
        model=RegistryPerson,
        identity="qid",
        claims=lambda person: [
            ("overrides.x_accounts", handle.casefold()) for handle in person.overrides.x_accounts
        ],
        claimed_as="an X account",
    )


def load_publishers(path: Path) -> tuple[RegistryPublisher, ...]:
    """Return the publishers of ``publishers.yaml``; raise ``RegistryError`` on any problem.

    A host belongs to one publisher only: no publisher lists another's domain or host.
    """
    return _load(
        path,
        key="publishers",
        model=RegistryPublisher,
        identity="domain",
        claims=lambda publisher: [
            ("domain", publisher.domain),
            *(("hosts", host) for host in publisher.hosts),
        ],
        claimed_as="a host",
    )


def load_topics(path: Path) -> tuple[RegistryTopic, ...]:
    """Return the themes of ``topics.yaml``; raise ``RegistryError`` on any problem.

    Two themes never share a slug, nor a label (case ignored): a reader could not tell them
    apart.
    """
    return _load(path, key="topics", model=RegistryTopic, identity="slug", unique="label_fr")


def _entries(path: Path, key: str) -> list[object]:
    file = path.as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RegistryError([RegistryIssue(file, "file not found")]) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise RegistryError([RegistryIssue(file, f"cannot read the file ({exc})")]) from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        problem = getattr(exc, "problem", None) or "syntax error"
        line = None if mark is None else f"line {mark.line + 1}"
        raise RegistryError([RegistryIssue(file, f"invalid YAML: {problem}", entry=line)]) from exc
    if not isinstance(data, dict) or set(data) != {key}:
        raise RegistryError([RegistryIssue(file, f"the file must hold one top-level key, {key!r}")])
    entries = data[key]
    if not isinstance(entries, list) or not entries:
        raise RegistryError([RegistryIssue(file, "must be a non-empty list", field=key)])
    return entries


def _label(index: int, raw: object, identity: str) -> str:
    value = raw.get(identity) if isinstance(raw, dict) else None
    return f"entry {index} ({value})" if isinstance(value, str) and value else f"entry {index}"


def _load[M: BaseModel](
    path: Path,
    *,
    key: str,
    model: type[M],
    identity: str,
    unique: str | None = None,
    claims: Callable[[M], Iterable[tuple[str, str]]] | None = None,
    claimed_as: str = "",
) -> tuple[M, ...]:
    """The entries of a file. ``identity`` names an entry and is never repeated; neither is
    ``unique``, a text field compared without case. ``claims`` gives the (field, name) pairs of
    an entry: two entries never claim one name, which is ``claimed_as`` (``a host``)."""
    file = path.as_posix()
    items: list[M] = []
    issues: list[RegistryIssue] = []
    first_seen: dict[object, int] = {}
    first_named: dict[str, int] = {}
    claimed_by: dict[str, int] = {}
    for index, raw in enumerate(_entries(path, key), start=1):
        label = _label(index, raw, identity)
        if not isinstance(raw, dict):
            issues.append(RegistryIssue(file, "an entry must be a set of fields", entry=label))
            continue
        try:
            item = model.model_validate(raw)
        except ValidationError as exc:
            issues.extend(
                RegistryIssue(
                    file,
                    error["msg"],
                    entry=label,
                    field=".".join(str(part) for part in error["loc"]) or None,
                )
                for error in exc.errors(include_url=False)
            )
            continue
        value = getattr(item, identity)
        if value in first_seen:
            issues.append(
                RegistryIssue(
                    file, f"duplicate of entry {first_seen[value]}", entry=label, field=identity
                )
            )
            continue
        name = None if unique is None else str(getattr(item, unique)).casefold()
        if name is not None and name in first_named:
            issues.append(
                RegistryIssue(
                    file, f"same label as entry {first_named[name]}", entry=label, field=unique
                )
            )
            continue
        names = [] if claims is None else list(claims(item))
        taken = [
            RegistryIssue(
                file,
                f"{claimed} is already {claimed_as} of entry {claimed_by[claimed]}",
                entry=label,
                field=field,
            )
            for field, claimed in names
            if claimed in claimed_by
        ]
        if taken:
            issues.extend(taken)
            continue
        first_seen[value] = index
        if name is not None:
            first_named[name] = index
        claimed_by.update((claimed, index) for _, claimed in names)
        items.append(item)
    if issues:
        raise RegistryError(issues)
    return tuple(items)
