# Wikidata fixtures

`sparql_persons.json` is a real response of the Wikidata Query Service, recorded on 2026-12-02
and stored as returned (only the line endings are normalised). The query is the one built by
`paroles.adapters.sources.wikidata.build_query` for three items: Q5829, Q12963 and Q3052772.

Wikidata's structured data is published under CC0, and the three persons are public figures.
Q5829 and Q3052772 are listed in `data/registry/persons.yaml`; Q12963 was removed from it on
2026-12-04 (its two National Assembly IDs) and stays here as the test case for that ambiguity.
They were picked for what their data lets the tests check, not for who they are:

- Q5829: the name exists only under the language code `mul`; dates known to the day and to the
  year; one National Assembly ID.
- Q12963: two National Assembly IDs (an ambiguity the sync must not resolve by itself); party
  memberships without any date.
- Q3052772: no National Assembly ID; a date known to the month.

The aliases in the file are Wikidata's, unfiltered. They are test data for the parser and say
nothing on behalf of the project.

Cases the recorded response does not hold (unknown values, an organisation without a label, a
statement returned on several rows, a date coarser than the year) are built by hand in
`tests/unit/test_wikidata.py`, with made-up identifiers. The response was recorded before the
query read X accounts (P2002, S21) and "instance of human" (P31 Q5, S25): it holds neither, and
the X accounts and the human rows of the tests are built by hand the same way (invented handles,
made-up items).

To record it again after a change of the query, fetch the same three items through
`WikidataPersonDirectory` with a cache directory and copy the cached file here. The expected
values in the tests then follow the new state of Wikidata.
