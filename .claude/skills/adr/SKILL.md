---
name: adr
description: Create a new Architecture Decision Record in docs/adr from the template and update the ADR index. Use when a structural decision is made (model/provider choice, new dependency, schema principle, threshold, license).
argument-hint: ["decision title"]
---

Create an ADR titled: $ARGUMENTS

1. List docs/adr/ to find the next number NNNN (4 digits, zero-padded).
2. Copy docs/adr/0000-template.md to docs/adr/NNNN-<kebab-case-title>.md and fill every section in French:
   context (with links to evidence: eval results files, benchmarks, docs), options considered (at least 2, with pros/cons),
   decision, consequences (positive, negative, follow-ups), status `proposed` (I will switch to `accepted`).
3. Base claims on evidence in the repo (evals/results, benchmarks) — mark anything unverified with ⚠️.
4. If it supersedes another ADR, update the old one's status to `superseded by NNNN`.
5. Add a line to docs/adr/README.md (index table: number, title, status, date).
