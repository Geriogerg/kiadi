# Backend review: full analysis, critique, fix plan and documentation update

> Prompt for an independent review session (Claude Code, Fable model). Paste the block below into a fresh session
> opened at the repository root, or write: `Read docs/prompts/backend-review.md and follow the prompt in it.`

```
You are an independent senior reviewer (backend, search/ML systems, data). You have NOT written this code. Give an
honest, evidence-based analysis and critique of the backend of `paroles` as it stands, then a plan to fix what you find,
then bring the documentation in line with the code and the plan.
I want the truth, not reassurance: say what is broken, fragile, over-built or missing, and what is genuinely solid.

## 0. Ground rules (absolute)
- Until the report is written (§4), read-only. Then you edit documentation only (§5). Never touch source code, tests,
  migrations, fixtures, configs, the Makefile, CI, hooks or locked eval sets. Do not fix any code, even trivially:
  code fixes come later, from your plan.
- No commit and no push: I review and commit myself.
- Nothing that writes to the dev database: no `make migrate`, `make seed`, `make fmt`, no `registry sync` or `import`
  without `--dry-run`.
- No paid or external API call, no `ml`/`live` tests, no `uv sync --extra ml`, no model download. Never read `.env*`
  (.env.example is allowed).
- Evidence or it did not happen: every finding cites file:line, a test name, or a command with the relevant output.
  Do not trust commit messages, the roadmap's ticks or its long "Code fait" notes: check the code.
- Out of scope: political neutrality, balance, coverage of parties (postponed by the maintainer, ADR-0010); the frontend
  (a skeleton) except where the backend API shape blocks it; V2/V3 features, except whether today's design blocks them.

## 1. Context (facts to verify, not conclusions)
- Product: test a user's hypothesis ("X supports Y") against real, sourced statements of public figures; show "Pour" and
  "Contre" passages, a sourced summary and a % conclusion computed by code (CLAUDE.md, ADR-0010). MVP data = Assemblée
  nationale plenary records, 17th legislature (ADR-0011).
- Roadmap (docs/05-roadmap.md, "Suivi"): S00–S11 code done; S11, the last backend step, added the claim search API
  (SSE, cache, rate limit, conclusion, summary; ADR-0018, migration 0015), its latency to be measured at S17. S08b
  (annotation) not done, so no measured retrieval or stance quality. No Mistral key yet: neither the stance classifier
  nor the summary writer has ever made a real LLM call. Frontend not started (S12).
- Size: ~17k lines in backend/src, ~20.5k in backend/tests, about 250 commits since 2026-11-30. About 70 stance-related
  commits on 7–8 December, including eight successive adversarial verification rounds on evidence location and
  hypothesis normalization (domain/stance.py, domain/hypothesis.py).

## 2. Method (be efficient)
Step A, orient (yourself, keep it short). Read CLAUDE.md; docs/05-roadmap.md §5.0, "Suivi", and S03 to S11 (skim the
long "Code fait" notes); docs/adr/README.md and ADR-0010, 0011, 0013, 0017, 0018; docs/03-architecture.md §3.2,
§3.3.5, §3.4, §3.5; docs/04-quality.md §4.4. Find hotspots: file sizes,
`git log --format= --name-only | sort | uniq -c | sort -rn | head -30`, `grep -rn "noqa\|type: ignore" backend/src | wc -l`.

Step B, baseline (yourself). Run and record pass/fail counts and duration: `make lint`; `make test` (add
`--durations=15`); `make test-int` if Docker is running (otherwise write "not run: Docker unavailable"); coverage of
the fast suite: `cd backend && uv run pytest -m "not slow and not integration and not ml and not live" --cov=paroles
--cov-report=term-missing:skip-covered -q`. End to end: if the dev DB is up and has passages and vectors, run
`uv run paroles search` with three hypotheses of your own on persons from data/registry/persons.yaml and judge the
results as a user would. If it cannot run without installing or writing anything, that is a finding: write down what
blocks the path "AN archive → import → segment → embed → search → stance → conclusion and summary" today.

Model budget: you run on Fable, which is scarce. Spend it on judgment (orientation, the end-to-end check, verification,
the report, the plan); give the breadth work to subagents on Opus. Keep command outputs short (`| tail -40`).

Step C, parallel lanes. Launch these five subagents in ONE message (Agent tool), each with `model: "opus"`, lane 2
included (its agent definition pins Sonnet; the override wins). Give each its lane, the ground rules of
§0 (read-only for them, always), the severity scale of §3 and this return format: at most 12 findings, each with title,
severity, evidence, why it matters for THIS product, proposed fix, effort in hours, confidence (high/medium/low); then
at most 5 "solid, keep as is" points, the documentation that is wrong or missing in their lane (file, what it says,
what the code does), and open questions. No style nits, nothing ruff/mypy already enforce.
1. Domain and application logic: entities, import pipeline, attribution, dates, segmentation, stance contract, evidence
   location, hypothesis normalization, conclusion, summary checks. Correctness on real inputs, and whether the
   complexity of stance.py and hypothesis.py is proportionate to the risk it removes (would a simpler rule plus an
   accepted false-reject rate do?).
2. Data layer (subagent type `schema-reviewer`): models, migrations 0001–0015, repositories, mappers, roles and grants,
   revisions, `is_searchable` filtering on every read, cascades, indexes and query plans on the search path, retention.
3. Search, ML and evaluation: hybrid retrieval and fusion, reranker, embedders, Mistral and NLI adapters, the summary
   writer, prompts (including prompt injection through the user's hypothesis), cache keys, cost and budget guard under
   concurrent searches, cassettes, eval harness validity (split lock, leakage, bootstrap, thresholds). What will most
   likely go wrong on the first real Mistral run and on the first S08b measurement, and can S11's targets be met
   (first result < 4 s, all < 15 s, cached < 500 ms)?
4. API, security, ops: FastAPI app, middleware, errors, settings and secrets, logging (no secret or personal data),
   the claim search API (api/claims.py: SSE, rate limiting, cache, noindex, share ids), Docker/Compose, CI workflows,
   Claude hooks, public-repo hygiene (scan history for secrets, e-mails, IPs, full texts), backend items of
   docs/08-legal-checklist.md.
5. Tests, architecture and process: do the tests check behaviour or implementation, duplication, slow or flaky tests,
   fixture READMEs; strength of the import-linter contracts; dead or empty packages (community, pipelines, worker);
   doc drift across CLAUDE.md, README.md, docs/ and .env.example vs Settings; effort allocation (churn, the
   verification rounds) and whether the process (TDD, reviews, docs per commit) is paying for itself at this stage.

Step D, verify (yourself). Re-open the cited code for every Critical and Major finding and confirm it with a concrete
input, a command or a reasoning you can show. Drop or downgrade what you cannot confirm; merge duplicates across lanes;
credit the lane. You may run throwaway checks with `uv run python -c` or a temporary file outside the repository,
deleted afterwards.

Step E, write the report (§4). Step F, update the documentation (§5). Step G, reply (§6).

## 3. Severity
- Critical: can show a user something that breaks a non-negotiable principle (words not verbatim or not sourced, a
  passage that is not searchable or whose check contradicts it made visible, a conclusion or quote written by the LLM,
  a wrong speaker attribution, a day or month the source did not state); leaks a secret or personal data; loses or
  corrupts data or history; or makes the MVP impossible as designed.
- Major: likely failure or wrong result in normal use (first real LLM run, concurrency, S11 performance targets),
  a critical path without a meaningful test, or a design that forces a rewrite before V2.
- Minor: real but bounded; fix when touching the area. Skip nits entirely.
- Separate from defects: "over-engineering" (complexity above its value: say what to simplify or delete, and the risk)
  and "decisions to challenge" (an ADR or principle you think is wrong: evidence, what it costs today, the alternative).
- Documentation that contradicts the code is a finding too ("doc drift"), usually Minor; Major if following it would
  make someone break a principle, lose data or fail to run the project.

## 4. Report (in French, like all docs/): docs/reviews/2026-12-backend.md
Readable in 20 minutes: about 30 findings at most, no padding; an area that is fine gets one line.
1. Verdict (15 lines max): overall state; is the backend ready for the frontend (S12); the 5 biggest risks.
2. State per area: table area | solide / correct / fragile / cassé | one sentence | finding IDs.
3. Findings: table sorted by severity: ID (C-01…), severity, area, title, evidence, impact, fix, effort (h), confidence.
   Then up to 10 lines of detail per Critical or Major finding.
4. What is solid and must be kept (10 points max), so fixes do not break it.
5. Over-engineering and simplifications.
6. Decisions to challenge.
7. Unknowns to measure (quality, latency, cost): how to measure each, cheapest first.
8. Fix plan:
   - Batches (R01, R02…) in order of risk × cost, grouped: before S12 / before the first real Mistral run and
     S08b / before going online (S15–S18) / later or accepted.
   - Each batch: goal; findings covered; files; tests to write first (name + expected behaviour, TDD as in CLAUDE.md);
     docs to update when it is done (docs/*.md, ADR via /adr, roadmap tick); a verifiable done-when; effort in hours;
     dependencies; maintainer decision needed (options + your recommendation).
   - Each batch sized for one Claude Code session (≤ 3 h) and ending with a ready-to-paste Claude Code prompt in the
     roadmap's style (English, ≤ 15 lines).
   - Total effort against the capacity of ~15 h/week, and what it changes in the roadmap.
   - "Do not fix", with the reason for each.
9. Documentation: every file you changed in §5, one line each (what and why, finding ID), and the doc issues you left
   for the maintainer.
10. Appendix: commit reviewed (`git rev-parse HEAD`), commands run with their pass/fail counts, coverage, lanes run.

## 5. Documentation update (after the report)
Goal: every document tells the truth about the code at HEAD, and the fix plan is in the roadmap, ready to run.
- Fix doc drift you verified (§3), with the smallest edit that makes the text true; no rewriting for style. Usual
  suspects: CLAUDE.md (commands, repository map, stack, tooling: facts only), README.md, docs/03-architecture.md,
  docs/04-quality.md, docs/07-evaluation.md, docs/11-format-entree.md, docs/ops/*.md, docs/adr/README.md (index only),
  .env.example against Settings (placeholders only, never a real value).
- docs/09-risks.md: add the risks the review found that are not there yet, with their parade (link to the R batch).
- docs/05-roadmap.md:
  - add a section "Revue du backend (décembre 2026)" with one step per batch, `### R01 · <title>`, in the exact format
    of the S steps (Objectif, Prérequis, Tâches, Critères d'acceptation, Tests, Docs à mettre à jour, Durée,
    Prompt Claude Code), so that `/step R01` can run it;
  - add the R steps to "Suivi" where they belong in the order;
  - correct a tick only with evidence (a box ticked for work that is not done, or the reverse).
  Keep the existing text of the S steps and their "Code fait" notes: they are history.
- Do not edit: CLAUDE.md's principles, working rules and "Do NOT" lists, accepted ADRs (records: propose a new ADR or a
  supersession in the report instead), docs/legal/ (list the issues), docs/prompts/ and docs/ops/passation-*.md
  (history), and anything that depends on a decision I have not taken (write "à décider" in the report).
- Docs are in French, in the existing tone; CLAUDE.md stays in English.
- Split the work: give the doc-drift fixes to one subagent (`model: "opus"`) with the verified list (file, wrong text,
  what the code does at file:line) and the rules above; write the roadmap R steps and the risks yourself. Then read
  `git diff -- CLAUDE.md README.md docs .env.example` and correct anything inaccurate or out of scope.

## 6. Final reply
In the conversation, in 50 lines at most: the verdict; the list of R steps (title, effort, decision needed); the
decisions I must take; the documentation files you changed (one line each); proposed Conventional Commit messages to
group them (e.g. `docs(review): ...`, `docs(roadmap): ...`). Then stop: do not start fixing, do not commit.
```
