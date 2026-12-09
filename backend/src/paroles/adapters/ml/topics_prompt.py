# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned prompt of the arbiter of themes (roadmap S14, ADR-0017).

One file per version, ``prompts/topics_v<N>.md``, in sections marked ``<!-- section: name -->``:

- ``system``: the task and its rules;
- ``user``: the message of one passage, with ``{passage}`` and ``{topics}``;
- ``topic``: how each candidate theme is shown, with ``{slug}``, ``{label}`` and ``{definition}``;
- ``correction``: sent after a refused answer, with ``{reason}``;
- ``reasons``: one line ``- <code> : <explanation>`` per reason an answer can be refused for.

The answer is a list of slugs among the candidates of the request: its schema lists them, so
the version hashes the schema without them, with the sections.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from paroles.adapters.ml.prompt_file import fill, prompt_version, read_reasons, read_sections
from paroles.domain.registry import RegistryTopic

SECTIONS = ("system", "user", "topic", "correction", "reasons")


def answer_schema(slugs: Sequence[str]) -> dict[str, object]:
    """``{"topics": [...]}``, each item one of ``slugs``: labels only, no free text."""
    return {
        "type": "object",
        "properties": {
            "topics": {"type": "array", "items": {"type": "string", "enum": list(slugs)}}
        },
        "required": ["topics"],
        "additionalProperties": False,
    }


@dataclass(frozen=True, slots=True)
class TopicsPrompt:
    name: str
    system: str
    user: str
    topic: str
    correction: str
    reasons: Mapping[str, str]
    version: str

    @classmethod
    def load(cls, path: Path) -> "TopicsPrompt":
        """The prompt of ``path``.

        Raises:
            ConfigurationError: If the file lacks a section or a reason line is malformed.
        """
        sections = read_sections(path, SECTIONS)
        reasons = read_reasons(sections["reasons"], path)
        recipe = {
            **{name: sections[name] for name in SECTIONS if name != "reasons"},
            "reasons": reasons,
            "schema": answer_schema(()),
        }
        return cls(
            name=path.stem,
            system=sections["system"],
            user=sections["user"],
            topic=sections["topic"],
            correction=sections["correction"],
            reasons=reasons,
            version=prompt_version(path.stem, recipe),
        )

    def user_message(self, passage: str, candidates: Sequence[RegistryTopic]) -> str:
        """The message of one passage: its words, then each candidate theme with its definition."""
        shown = "\n".join(
            fill(self.topic, slug=topic.slug, label=topic.label_fr, definition=topic.definition_fr)
            for topic in candidates
        )
        return fill(self.user, passage=passage, topics=shown)

    def correction_message(self, reason: str) -> str:
        """Why the previous answer was refused, from the prompt's own explanations."""
        return fill(self.correction, reason=self.reasons.get(reason, reason))
