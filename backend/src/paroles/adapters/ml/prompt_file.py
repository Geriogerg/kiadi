# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versioned prompt files (ADR-0017): sections, refusal reasons, placeholders and the version.

A prompt lives in ``prompts/<name>_v<N>.md``, in sections marked ``<!-- section: name -->``.
Its version is ``<name>@<hash>``, where the hash covers everything that shapes a request: a
change to any part of what the model is asked changes the version, so nothing stored under the
old one is reused.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from paroles.domain.errors import ConfigurationError

_MARKER = re.compile(r"^<!-- section: ([a-z]+) -->$", re.MULTILINE)
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_REASON = re.compile(r"^- ([a-z_]+) : (.+)$")


def read_sections(path: Path, names: Sequence[str]) -> dict[str, str]:
    """The sections of the file, by name.

    Raises:
        ConfigurationError: If the file lacks one of ``names``, repeats one, or has another.
    """
    text = path.read_text(encoding="utf-8")
    markers = list(_MARKER.finditer(text))
    found = [marker.group(1) for marker in markers]
    if sorted(found) != sorted(names):
        raise ConfigurationError(f"{path}: sections must be {', '.join(names)}, once each")
    ends = [marker.start() for marker in markers[1:]] + [len(text)]
    return {
        marker.group(1): text[marker.end() : end].strip()
        for marker, end in zip(markers, ends, strict=True)
    }


def read_reasons(section: str, path: Path) -> dict[str, str]:
    """The explanation of each refusal code, one line ``- <code> : <explanation>`` each.

    Raises:
        ConfigurationError: If a line is malformed.
    """
    reasons: dict[str, str] = {}
    for line in section.splitlines():
        match = _REASON.match(line.strip())
        if match is None:
            raise ConfigurationError(f"{path}: reason lines read '- <code> : <text>'")
        reasons[match.group(1)] = match.group(2)
    return reasons


def prompt_version(name: str, recipe: Mapping[str, object]) -> str:
    """``<name>@<first 8 hex of the SHA-256 of the recipe>``."""
    canonical = json.dumps(recipe, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return f"{name}@{hashlib.sha256(canonical).hexdigest()[:8]}"


def fill(template: str, **values: str) -> str:
    """Replace each placeholder in one pass: a value that contains ``{passage}`` stays as is,
    and a placeholder without a value is left as written."""
    return _PLACEHOLDER.sub(lambda match: values.get(match.group(1), match.group(0)), template)
