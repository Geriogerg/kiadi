# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned prompt of the LLM stance classifier (roadmap S10, ADR-0017).

One file per version, ``prompts/stance_v<N>.md``, in sections marked ``<!-- section: name -->``:

- ``system``: the task, the labels, the flags and the rules of the annotation guide;
- ``examples``: hand-written examples with fictional speakers (left out by the zero-shot
  variant);
- ``user``: the message of one classification, with ``{hypothesis}``, ``{passage}``,
  ``{context_before}`` and ``{context_after}``;
- ``correction``: sent after a refused answer, with ``{reason}``;
- ``reasons``: one line ``- <code> : <explanation>`` per reason an answer can be refused for.

The version hashes everything that shapes a request: the sections used, the JSON schema of
the answer and how much context is shown. Changing any of them changes ``prompt_version``, so
no cached judgment survives a change of what the model was asked.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.stance import StanceInput

SECTIONS = ("system", "examples", "user", "correction", "reasons")
# Context passages shown on each side of the passage: the nearest one.
CONTEXT_PASSAGES = 1
_MARKER = re.compile(r"^<!-- section: ([a-z]+) -->$", re.MULTILINE)
_PLACEHOLDER = re.compile(r"\{(hypothesis|passage|context_before|context_after|reason)\}")
_REASON = re.compile(r"^- ([a-z_]+) : (.+)$")
NO_CONTEXT = "(aucun)"
# The answer, in this order: the evidence is written before the label. Only the keywords the
# Mistral documentation shows for strict structured output, and ``enum``.
ANSWER_SCHEMA: Mapping[str, object] = {
    "type": "object",
    "properties": {
        "evidence": {"type": "string"},
        "label": {"type": "string", "enum": [label.value for label in StanceLabel]},
        "flags": {
            "type": "array",
            "items": {"type": "string", "enum": [flag.value for flag in StanceFlag]},
        },
        "confidence": {"type": "number"},
    },
    "required": ["evidence", "label", "flags", "confidence"],
    "additionalProperties": False,
}


def _sections(text: str, source: Path) -> dict[str, str]:
    markers = list(_MARKER.finditer(text))
    names = [marker.group(1) for marker in markers]
    if sorted(names) != sorted(SECTIONS):
        raise ConfigurationError(f"{source}: sections must be {', '.join(SECTIONS)}, once each")
    ends = [marker.start() for marker in markers[1:]] + [len(text)]
    return {
        marker.group(1): text[marker.end() : end].strip()
        for marker, end in zip(markers, ends, strict=True)
    }


@dataclass(frozen=True, slots=True)
class StancePrompt:
    name: str
    system: str
    user: str
    correction: str
    reasons: Mapping[str, str]
    schema: Mapping[str, object]
    version: str

    @classmethod
    def load(
        cls, path: Path, *, examples: bool, schema: Mapping[str, object] = ANSWER_SCHEMA
    ) -> "StancePrompt":
        """The prompt of ``path``, with its examples or without them (zero-shot).

        Raises:
            ConfigurationError: If the file lacks a section or a reason line is malformed.
        """
        sections = _sections(path.read_text(encoding="utf-8"), path)
        reasons: dict[str, str] = {}
        for line in sections["reasons"].splitlines():
            match = _REASON.match(line.strip())
            if match is None:
                raise ConfigurationError(f"{path}: reason lines read '- <code> : <text>'")
            reasons[match.group(1)] = match.group(2)
        system = sections["system"]
        if examples:
            system = f"{system}\n\n{sections['examples']}"
        name = path.stem if examples else f"{path.stem}-zero"
        recipe = {
            "system": system,
            "user": sections["user"],
            "correction": sections["correction"],
            "reasons": reasons,
            "schema": schema,
            "context_passages": CONTEXT_PASSAGES,
        }
        canonical = json.dumps(recipe, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return cls(
            name=name,
            system=system,
            user=sections["user"],
            correction=sections["correction"],
            reasons=reasons,
            schema=schema,
            version=f"{name}@{hashlib.sha256(canonical).hexdigest()[:8]}",
        )

    def user_message(self, hypothesis: str, passage: StanceInput) -> str:
        """The message of one classification: the nearest context passage on each side."""
        before = passage.context_before[-CONTEXT_PASSAGES:]
        after = passage.context_after[:CONTEXT_PASSAGES]
        return _fill(
            self.user,
            hypothesis=hypothesis,
            passage=passage.text,
            context_before="\n".join(before) or NO_CONTEXT,
            context_after="\n".join(after) or NO_CONTEXT,
        )

    def correction_message(self, reason: str) -> str:
        """Why the previous answer was refused, from the prompt's own explanations."""
        return _fill(self.correction, reason=self.reasons.get(reason, reason))


def _fill(template: str, **values: str) -> str:
    """Replace each placeholder in one pass: a value that contains ``{passage}`` stays as is."""
    return _PLACEHOLDER.sub(lambda match: values.get(match.group(1), match.group(0)), template)
