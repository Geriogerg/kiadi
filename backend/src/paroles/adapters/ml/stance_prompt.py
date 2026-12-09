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
the answer, how much context is shown and which passages it is (``CONTEXT_RULE``). Changing
any of them changes ``prompt_version``, so no cached judgment survives a change of what the
model was asked.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from paroles.adapters.ml.prompt_file import fill, prompt_version, read_reasons, read_sections
from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.stance import CONTEXT_RULE, StanceInput

SECTIONS = ("system", "examples", "user", "correction", "reasons")
# Context passages shown on each side of the passage: the nearest one.
CONTEXT_PASSAGES = 1
NO_CONTEXT = "(aucun)"
# The hypothesis is the user's text, shown between tags (stance_v2): its angle brackets become
# single guillemets, so that it can neither close its block nor open another (roadmap R03).
HYPOTHESIS_ESCAPES: Mapping[str, str] = {"<": "\u2039", ">": "\u203a"}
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


@dataclass(frozen=True, slots=True)
class StancePrompt:
    name: str
    system: str
    # The examples section the system message holds; empty for the zero-shot variant.
    examples: str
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
        sections = read_sections(path, SECTIONS)
        reasons = read_reasons(sections["reasons"], path)
        system = sections["system"]
        shown = sections["examples"] if examples else ""
        if shown:
            system = f"{system}\n\n{shown}"
        name = path.stem if examples else f"{path.stem}-zero"
        recipe = {
            "system": system,
            "user": sections["user"],
            "correction": sections["correction"],
            "reasons": reasons,
            "schema": schema,
            "context_passages": CONTEXT_PASSAGES,
            "context_rule": CONTEXT_RULE,
            "hypothesis_escapes": dict(HYPOTHESIS_ESCAPES),
        }
        return cls(
            name=name,
            system=system,
            examples=shown,
            user=sections["user"],
            correction=sections["correction"],
            reasons=reasons,
            schema=schema,
            version=prompt_version(name, recipe),
        )

    def user_message(self, hypothesis: str, passage: StanceInput) -> str:
        """The message of one classification: the nearest context passage on each side."""
        before = passage.context_before[-CONTEXT_PASSAGES:]
        after = passage.context_after[:CONTEXT_PASSAGES]
        return fill(
            self.user,
            hypothesis=hypothesis.translate({ord(c): to for c, to in HYPOTHESIS_ESCAPES.items()}),
            passage=passage.text,
            context_before="\n".join(before) or NO_CONTEXT,
            context_after="\n".join(after) or NO_CONTEXT,
        )

    def correction_message(self, reason: str) -> str:
        """Why the previous answer was refused, from the prompt's own explanations."""
        return fill(self.correction, reason=self.reasons.get(reason, reason))
