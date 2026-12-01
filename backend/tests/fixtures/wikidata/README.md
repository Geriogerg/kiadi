# Wikidata fixtures

`sparql_persons.json` has the exact shape of a response of the Wikidata Query Service to the
query built by `paroles.adapters.sources.wikidata.build_query` (SPARQL 1.1 JSON results, as
recorded on 2026-12-01). Every value in it is synthetic: the persons, parties and positions do
not exist. It covers the cases the parser must handle: names kept only under the language code
`mul`, a statement returned on several rows, unknown values (blank nodes), an organisation
without a label, an invalid country code and two National Assembly IDs for one person.
