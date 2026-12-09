# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes of passages (roadmap S14, docs/02-tech-study.md §2.6): a controlled taxonomy.

A passage gets every theme it is close enough to; nothing here reads a model or a database.
"""

import hashlib
import json
from dataclasses import dataclass

from paroles.domain.registry import RegistryTopic

_VERSION_CHARS = 12


@dataclass(frozen=True, slots=True)
class Taxonomy:
    """The themes of ``topics.yaml``, in the order of the file."""

    topics: tuple[RegistryTopic, ...]

    @property
    def slugs(self) -> tuple[str, ...]:
        return tuple(topic.slug for topic in self.topics)

    @property
    def version(self) -> str:
        """A short hash of what a label is computed from: slugs, definitions and examples.

        The order of the file and the labels shown to readers do not change it.
        """
        content = sorted(
            (topic.slug, topic.definition_fr, list(topic.examples)) for topic in self.topics
        )
        text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()[:_VERSION_CHARS]
