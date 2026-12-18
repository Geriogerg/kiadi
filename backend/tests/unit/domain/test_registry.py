# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import date

import pytest
from pydantic import ValidationError

from paroles.domain.enums import DatePrecision, PersonKind, PublisherKind, TrustTier
from paroles.domain.registry import RegistryPerson, RegistryPublisher, RegistryTopic


def _person(**overrides: object) -> RegistryPerson:
    data: dict[str, object] = {
        "qid": "Q1234567",
        "display_name": "Personne Exemple",
        "in_mvp_scope": True,
    }
    return RegistryPerson.model_validate(data | overrides)


def _publisher(**overrides: object) -> RegistryPublisher:
    data: dict[str, object] = {
        "domain": "exemple.example",
        "name": "Éditeur Exemple",
        "kind": "media",
        "trust_tier": "identified_media",
    }
    return RegistryPublisher.model_validate(data | overrides)


def _field(error: ValidationError) -> str:
    return ".".join(str(part) for part in error.errors()[0]["loc"])


def test_person_defaults() -> None:
    person = _person()

    assert person.kind is PersonKind.POLITICIAN
    assert person.country_codes == ("FR",)
    assert person.overrides.match_aliases == ()
    assert person.overrides.affiliations == ()


def test_person_with_overrides() -> None:
    person = _person(
        country_codes=["FR", "BE"],
        overrides={
            "match_aliases": ["P. Exemple"],
            "affiliations": [
                {
                    "org_label": "Parti Exemple",
                    "org_wikidata_qid": "Q42",
                    "role": "member",
                    "start_date": date(2020, 1, 1),
                    "end_date": "2022-06-30",
                }
            ],
        },
    )

    assert person.country_codes == ("FR", "BE")
    assert person.overrides.match_aliases == ("P. Exemple",)
    affiliation = person.overrides.affiliations[0]
    assert affiliation.org_label == "Parti Exemple"
    assert affiliation.end_date == date(2022, 6, 30)


def test_entries_are_immutable() -> None:
    person = _person()

    with pytest.raises(ValidationError, match="frozen"):
        person.display_name = "Autre"  # type: ignore[misc]  # the write must fail at runtime


@pytest.mark.parametrize("qid", ["Q00000", "Q0", "Q", "q123", "123", "Q12a", " ", ""])
def test_person_refuses_an_invalid_qid(qid: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _person(qid=qid)

    assert _field(caught.value) == "qid"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("display_name", ""),
        ("display_name", "   "),
        ("display_name", 12),
        ("in_mvp_scope", "yes"),
        ("in_mvp_scope", 1),
        ("country_codes", []),
        ("country_codes", ["fr"]),
        ("country_codes", ["FRA"]),
        ("country_codes", "FR"),
    ],
)
def test_person_refuses_an_invalid_field(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as caught:
        _person(**{field: value})

    assert _field(caught.value).split(".")[0] == field


@pytest.mark.parametrize("missing", ["qid", "display_name", "in_mvp_scope"])
def test_person_requires_its_fields(missing: str) -> None:
    data = _person().model_dump(mode="json", exclude={missing, "overrides", "country_codes"})

    with pytest.raises(ValidationError) as caught:
        RegistryPerson.model_validate(data)

    assert _field(caught.value) == missing
    assert caught.value.errors()[0]["type"] == "missing"


def test_person_refuses_an_unknown_field() -> None:
    with pytest.raises(ValidationError) as caught:
        _person(displayname="Personne Exemple")

    assert _field(caught.value) == "displayname"
    assert caught.value.errors()[0]["type"] == "extra_forbidden"


def test_overrides_refuse_an_unknown_field() -> None:
    with pytest.raises(ValidationError) as caught:
        _person(overrides={"alias": ["P. Exemple"]})

    assert _field(caught.value) == "overrides.alias"


# ADR-0034 point 15: the X accounts the maintainer checked, and those Wikidata gives that are
# not the person's. Invented handles: the maintainer writes the real ones (docs/ops/dev.md).
def test_persons_yaml_accepts_checked_and_excluded_x_accounts() -> None:
    person = _person(
        overrides={
            "x_accounts": ["Compte_Fictif", " compte_bis "],
            "x_accounts_excluded": ["homonyme_1"],
        }
    )

    assert person.overrides.x_accounts == ("Compte_Fictif", "compte_bis")
    assert person.overrides.x_accounts_excluded == ("homonyme_1",)
    assert (_person().overrides.x_accounts, _person().overrides.x_accounts_excluded) == ((), ())


@pytest.mark.parametrize("field", ["x_accounts", "x_accounts_excluded"])
@pytest.mark.parametrize(
    "handle",
    ["@compte_fictif", "compte fictif", "compte-fictif", "compte_bien_trop_long", "", "compté", 12],
)
def test_an_x_account_is_written_as_x_writes_it(field: str, handle: object) -> None:
    # X's rules: 1 to 15 letters, digits or underscores, without the @.
    with pytest.raises(ValidationError) as caught:
        _person(overrides={field: [handle]})

    assert _field(caught.value) == f"overrides.{field}.0"


@pytest.mark.parametrize(
    "overrides",
    [
        {"x_accounts": ["Compte_Fictif", "compte_fictif"]},
        {"x_accounts_excluded": ["homonyme_1", "HOMONYME_1"]},
        {"x_accounts": ["compte_fictif"], "x_accounts_excluded": ["Compte_Fictif"]},
    ],
    ids=["checked-twice", "excluded-twice", "checked-and-excluded"],
)
def test_an_x_account_is_listed_once_case_ignored(overrides: dict[str, list[str]]) -> None:
    with pytest.raises(
        ValidationError, match=r"X account (compte_fictif|homonyme_1) is listed twice"
    ):
        _person(overrides=overrides)


def test_affiliation_refuses_an_end_before_its_start() -> None:
    affiliation = {
        "org_label": "Parti Exemple",
        "start_date": "2022-01-01",
        "end_date": "2021-01-01",
    }

    with pytest.raises(ValidationError, match="end_date is before start_date") as caught:
        _person(overrides={"affiliations": [affiliation]})

    assert _field(caught.value) == "overrides.affiliations.0"


@pytest.mark.parametrize("name", ["start", "end"])
def test_affiliation_refuses_a_precision_without_its_date(name: str) -> None:
    affiliation = {"org_label": "Parti Exemple", f"{name}_precision": "year"}

    with pytest.raises(ValidationError, match=f"{name}_precision is set without {name}_date"):
        _person(overrides={"affiliations": [affiliation]})


def test_affiliation_accepts_a_precision_and_refuses_an_unknown_one() -> None:
    affiliation = {"org_label": "Parti Exemple", "start_date": "2020-01-01"}

    person = _person(overrides={"affiliations": [affiliation | {"start_precision": "month"}]})
    assert person.overrides.affiliations[0].start_precision is DatePrecision.MONTH
    with pytest.raises(ValidationError) as caught:
        _person(overrides={"affiliations": [affiliation | {"start_precision": "decade"}]})
    assert _field(caught.value) == "overrides.affiliations.0.start_precision"


def test_affiliation_requires_a_label() -> None:
    with pytest.raises(ValidationError) as caught:
        _person(overrides={"affiliations": [{"role": "member"}]})

    assert _field(caught.value) == "overrides.affiliations.0.org_label"


def test_publisher_defaults() -> None:
    publisher = _publisher()

    assert publisher.kind is PublisherKind.MEDIA
    assert publisher.trust_tier is TrustTier.IDENTIFIED_MEDIA
    assert publisher.allowlisted_for_av is False
    assert publisher.license is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("domain", "https://exemple.example"),
        ("domain", "exemple.example/page"),
        ("domain", "Exemple.example"),
        ("domain", "exemple"),
        ("domain", ""),
        ("name", ""),
        ("kind", "newspaper"),
        ("trust_tier", "trusted"),
        ("allowlisted_for_av", "true"),
        ("license", ""),
    ],
)
def test_publisher_refuses_an_invalid_field(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as caught:
        _publisher(**{field: value})

    assert _field(caught.value) == field


def test_publisher_refuses_an_unknown_field() -> None:
    with pytest.raises(ValidationError) as caught:
        _publisher(trust="official")

    assert _field(caught.value) == "trust"


# S21 (ADR-0034 point 6): the other hosts a publisher's pages are served from, listed one by one.
def test_a_publisher_lists_its_other_hosts() -> None:
    assert _publisher().hosts == ()
    publisher = _publisher(hosts=["videos.exemple.example", "exemple-archives.example"])
    assert publisher.hosts == ("videos.exemple.example", "exemple-archives.example")


@pytest.mark.parametrize(
    ("hosts", "problem"),
    [
        (["Videos.exemple.example"], "pattern"),
        (["https://videos.exemple.example"], "pattern"),
        (["videos.exemple.example/page"], "pattern"),
        (["videos"], "pattern"),
        (["videos.exemple.example."], "pattern"),
        ([""], "pattern"),
        (["www.videos.exemple.example"], "without www"),
        (["exemple.example"], "the publisher's domain"),
        (["videos.exemple.example", "videos.exemple.example"], "listed twice"),
    ],
)
def test_a_publishers_hosts_are_plain_distinct_names(hosts: list[str], problem: str) -> None:
    with pytest.raises(ValidationError, match=problem) as caught:
        _publisher(hosts=hosts)

    assert _field(caught.value).split(".")[0] in {"hosts", ""}


def _topic(**overrides: object) -> RegistryTopic:
    data: dict[str, object] = {
        "slug": "sante",
        "label_fr": "Santé",
        "definition_fr": "L'hôpital, les soins, les médicaments et l'assurance maladie.",
        "examples": ["Les urgences de nos hôpitaux manquent de lits."],
    }
    return RegistryTopic.model_validate(data | overrides)


def test_a_topic_needs_a_slug_a_label_and_a_definition() -> None:
    topic = _topic()

    assert (topic.slug, topic.label_fr) == ("sante", "Santé")
    assert _topic(examples=[]).examples == ()
    for bad in (
        {"slug": "Santé"},  # lower-case ASCII, digits and single hyphens only
        {"slug": "sante-"},
        {"slug": "sante--publique"},
        {"label_fr": " "},
        {"definition_fr": ""},
        {"examples": [""]},
        {"definition": "a field the format does not know"},
    ):
        with pytest.raises(ValidationError):
            _topic(**bad)
