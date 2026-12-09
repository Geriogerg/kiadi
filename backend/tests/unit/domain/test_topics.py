# SPDX-License-Identifier: AGPL-3.0-or-later
from paroles.domain.registry import RegistryTopic
from paroles.domain.topics import Taxonomy


def _topic(slug: str = "sante", **overrides: object) -> RegistryTopic:
    data: dict[str, object] = {
        "slug": slug,
        "label_fr": slug.capitalize(),
        "definition_fr": f"Tout ce qui touche à {slug}.",
        "examples": [f"Un exemple sur {slug}."],
    }
    return RegistryTopic.model_validate(data | overrides)


def test_taxonomy_version_follows_definitions_and_examples() -> None:
    taxonomy = Taxonomy((_topic("sante"), _topic("retraites")))

    # What a label is computed from: the slugs, the definitions and the examples.
    assert Taxonomy((_topic("retraites"), _topic("sante"))).version == taxonomy.version
    assert Taxonomy((_topic("sante", label_fr="Soins"), _topic("retraites"))).version == (
        taxonomy.version
    )
    changed = (
        Taxonomy((_topic("sante"),)),
        Taxonomy((_topic("sante", definition_fr="L'hôpital."), _topic("retraites"))),
        Taxonomy((_topic("sante", examples=[]), _topic("retraites"))),
        Taxonomy((_topic("soins"), _topic("retraites"))),
    )
    assert len({taxonomy.version, *(other.version for other in changed)}) == len(changed) + 1
    assert len(taxonomy.version) == 12
    assert taxonomy.slugs == ("sante", "retraites")
