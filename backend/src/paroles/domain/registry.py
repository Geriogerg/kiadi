# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entries of the curated registry (``data/registry/*.yaml``).

The registry says who and which publishers the bulk imports cover.
"""

from datetime import date
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from paroles.domain.enums import DatePrecision, PersonKind, PublisherKind, TrustTier

Text = Annotated[str, StringConstraints(min_length=1)]
# A Wikidata item ID never has a leading zero, which also refuses the template's Q00000.
Qid = Annotated[str, StringConstraints(pattern=r"^Q[1-9]\d*$")]
CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
_LABEL = r"[a-z0-9]([a-z0-9-]*[a-z0-9])?"
WWW = "www."
DomainName = Annotated[str, StringConstraints(pattern=rf"^{_LABEL}(\.{_LABEL})+$")]
# The name of a topic in addresses and files: lower-case ASCII words joined by single hyphens.
TOPIC_SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
TopicSlug = Annotated[str, StringConstraints(pattern=TOPIC_SLUG_PATTERN, max_length=40)]


class _Entry(BaseModel):
    # Unknown keys are refused: a typo in a field name must not be silently ignored.
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class AffiliationOverride(_Entry):
    """A dated affiliation written by hand when Wikidata lacks it."""

    org_label: Text
    org_wikidata_qid: Qid | None = None
    role: Text | None = None
    start_date: date | None = None
    end_date: date | None = None
    # A date is written in full in the file; say `year` or `month` when only that much is known
    # (the rest of the date is then ignored). Without it, the date is taken as an exact day.
    start_precision: DatePrecision | None = None
    end_precision: DatePrecision | None = None

    @model_validator(mode="after")
    def _dates_in_order(self) -> Self:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        return self

    @model_validator(mode="after")
    def _precision_needs_a_date(self) -> Self:
        if self.start_precision and not self.start_date:
            raise ValueError("start_precision is set without start_date")
        if self.end_precision and not self.end_date:
            raise ValueError("end_precision is set without end_date")
        return self


class PersonOverrides(_Entry):
    """Manual complements to what Wikidata provides."""

    # Other names of the person, checked by a maintainer: the only aliases that automatic
    # speaker attribution may use. Wikidata's own aliases are kept apart, for search.
    match_aliases: tuple[Text, ...] = ()
    affiliations: tuple[AffiliationOverride, ...] = ()


class RegistryPerson(_Entry):
    qid: Qid
    display_name: Text
    in_mvp_scope: StrictBool
    kind: PersonKind = PersonKind.POLITICIAN
    country_codes: tuple[CountryCode, ...] = Field(default=("FR",), min_length=1)
    overrides: PersonOverrides = PersonOverrides()


class RegistryPublisher(_Entry):
    """A publisher. Its pages are those of its domain (``www.`` aside) and of the other hosts it
    lists one by one (ADR-0034 point 6): a subdomain it does not list is another site, which
    may be its readers' (blogs, forums)."""

    domain: DomainName
    name: Text
    kind: PublisherKind
    trust_tier: TrustTier
    allowlisted_for_av: StrictBool = False
    license: Text | None = None
    hosts: tuple[DomainName, ...] = ()

    @model_validator(mode="after")
    def _hosts_are_plain_and_distinct(self) -> Self:
        for host in self.hosts:
            if host.startswith(WWW):
                raise ValueError(f"write the host {host} without www. (it is matched without)")
            if host == self.domain:
                raise ValueError(f"{host} is the publisher's domain, matched already")
        if len(set(self.hosts)) != len(self.hosts):
            raise ValueError("a host is listed twice")
        return self

    @property
    def names(self) -> tuple[str, ...]:
        """Every host its pages are served from, ``www.`` aside: its domain, then its hosts."""
        return (self.domain, *self.hosts)


class RegistryTopic(_Entry):
    """A theme of the controlled taxonomy (``topics.yaml``, roadmap S14).

    A passage is given the theme when it is close to the definition and to the examples; the
    examples are sentences written for the taxonomy, never the words of a real person.
    """

    slug: TopicSlug
    label_fr: Text
    definition_fr: Text
    examples: tuple[Text, ...] = ()
