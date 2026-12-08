# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned prompt of the summary writer (roadmap S11, ADR-0010, ADR-0017).

One file per version, ``prompts/summary_v<N>.md``, in sections marked ``<!-- section: name -->``:

- ``system``: the task and its rules;
- ``user``: the message of one summary, with ``{hypothesis}`` and ``{passages}``;
- ``passage``: how each passage is shown, with ``{ref}`` (P1, P2…), ``{label}`` and ``{text}``;
- ``correction``: sent after a refused answer, with ``{reason}``;
- ``reasons``: one line ``- <code> : <explanation>`` per reason an answer can be refused for.

The version hashes everything that shapes a request: the sections, the words given for the
labels and the JSON schema of the answer.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from paroles.adapters.ml.prompt_file import fill, prompt_version, read_reasons, read_sections
from paroles.domain.enums import StanceLabel
from paroles.domain.ids import PassageId
from paroles.domain.summary import SummaryPassage

SECTIONS = ("system", "user", "passage", "correction", "reasons")
# How the labels are named to the writer: as the results page names them.
LABEL_WORDS: Mapping[StanceLabel, str] = {
    StanceLabel.SUPPORTS: "pour",
    StanceLabel.CONTRADICTS: "contre",
    StanceLabel.NUANCED: "nuancé",
    StanceLabel.OFF_TOPIC: "hors sujet",
}
# The references are checked in code against the passages given: the schema stays the same for
# every request.
ANSWER_SCHEMA: Mapping[str, object] = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "passages": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "passages"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sentences"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True)
class SummaryPrompt:
    name: str
    system: str
    user: str
    passage: str
    correction: str
    reasons: Mapping[str, str]
    schema: Mapping[str, object]
    version: str

    @classmethod
    def load(cls, path: Path, *, schema: Mapping[str, object] = ANSWER_SCHEMA) -> "SummaryPrompt":
        """The prompt of ``path``.

        Raises:
            ConfigurationError: If the file lacks a section or a reason line is malformed.
        """
        sections = read_sections(path, SECTIONS)
        reasons = read_reasons(sections["reasons"], path)
        recipe = {
            **{name: sections[name] for name in SECTIONS if name != "reasons"},
            "reasons": reasons,
            "labels": {label.value: word for label, word in LABEL_WORDS.items()},
            "schema": schema,
        }
        return cls(
            name=path.stem,
            system=sections["system"],
            user=sections["user"],
            passage=sections["passage"],
            correction=sections["correction"],
            reasons=reasons,
            schema=schema,
            version=prompt_version(path.stem, recipe),
        )

    @staticmethod
    def refs(passages: Sequence[SummaryPassage]) -> dict[str, PassageId]:
        """The short name of each passage, in order: P1, P2…"""
        return {f"P{rank}": item.passage_id for rank, item in enumerate(passages, start=1)}

    def user_message(self, hypothesis: str, passages: Sequence[SummaryPassage]) -> str:
        """The message of one summary: the hypothesis, then each passage with its label."""
        shown = "\n\n".join(
            fill(self.passage, ref=ref, label=LABEL_WORDS[item.label], text=item.text)
            for ref, item in zip(self.refs(passages), passages, strict=True)
        )
        return fill(self.user, hypothesis=hypothesis, passages=shown)

    def correction_message(self, reason: str) -> str:
        """Why the previous answer was refused, from the prompt's own explanations."""
        return fill(self.correction, reason=self.reasons.get(reason, reason))
