---
name: retro
description: Read-only retrospective of a phase or a commit range on main (e.g. /retro 1, /retro phase1, /retro ef67baf..HEAD). Compares the work to docs/05-roadmap.md and docs/prompts/<phase>.md, lists done / not done with evidence, weak points, deviations from CLAUDE.md, doc drift and the decisions the maintainer must take. Never changes code.
argument-hint: [phase or commit range, e.g. 1 | phase1 | ef67baf..HEAD]
disable-model-invocation: true
allowed-tools: Bash(git status), Bash(git log:*), Bash(git diff:*), Bash(git show:*), Bash(git branch:*), Bash(git merge-base:*), Bash(git rev-parse:*), Bash(make lint), Bash(make test), Bash(make test-int), Bash(pnpm test), Bash(gh pr list:*), Bash(gh pr view:*), Bash(gh pr checks:*), Bash(gh run list:*)
---

Retrospective of: $ARGUMENTS (empty = the phase in progress in `docs/05-roadmap.md`). All work is on `main` (no branches).

Review the work **with fresh eyes**: do not trust commit messages, PR descriptions, earlier summaries in this conversation
or ticked boxes. A claim counts as done only with evidence you produced or read yourself (code, test, command output).
If this conversation already contains the implementation of the work under review, tell me that `/clear` then `/retro` gives
a more independent review, and carry on.

## Read-only rule (absolute)

- Never use Edit, Write or NotebookEdit. Never run `make fmt`, `ruff --fix`, `eslint --fix`, `pnpm format`, `make migrate`,
  `make seed`, `paroles registry sync` (without `--dry-run`), any `ingest` without `--dry-run`, or anything that writes to the database,
  the repository or a remote (no commit, checkout/switch, stash, reset, rebase, push, PR comment, issue creation, roadmap tick).
- Never run `ml` or `live` tests, nor anything that calls a paid or external API.
- Never read `.env*` (denied by settings anyway).
- The report goes in the conversation only. If I want it saved, I will ask.

## 1. Resolve the scope

- Phase given (`phase1`, `phase-1`, `1`): phase N = the "Phase N" section of `docs/05-roadmap.md` (all its steps `Sxx`) and
  `docs/prompts/phase-N.md`. Code under review = what is on `main`. Commit range: from the first commit of the phase
  (find it with `git log --oneline` and the step ids, dates and files of the roadmap's "Fait" notes) to `HEAD`.
  Before 2026-12-04, phases were developed on branches since merged into `main`; their history is in `main` too.
- Commit range given (`ef67baf..HEAD`): commits = `git log --oneline <range>`, diff = `git diff <range>` (`--stat` first,
  then the files that matter). Infer the steps from the commits and the files touched.
- Always include uncommitted changes (`git status`, `git diff`), flagged as **uncommitted**.
- If `docs/prompts/phase-N.md` does not exist, say so and use the roadmap only. If the argument matches neither a phase nor a
  commit range, stop and tell me what exists.
- State the resolved scope at the top of the report: commit range, steps, sessions, files changed count.

## 2. Gather the reference

1. Read `CLAUDE.md` (principles, conventions, working rules, "Do NOT").
2. In `docs/05-roadmap.md`: for each step in scope, its objective, tasks, files, **Critères d'acceptation**, tests and risks,
   and its state in the "Suivi" list.
3. In `docs/prompts/phase-N.md`: every session in scope, its numbered tasks, its **Done when** and its **Notes**.
4. The docs these reference (`docs/03-architecture.md`, `docs/04-quality.md`, ADRs) only where needed to judge a criterion.

Build the checklist: one line per acceptance criterion / "Done when" item / numbered session task.

## 3. Collect evidence

- Read the code, tests, migrations and docs that each checklist item points to. Search for the tests the roadmap names.
- Run `make lint` and `make test`. Run `make test-int` if DB code, migrations or adapters are in scope (needs Docker; if Docker
  is not running, say "not run: Docker unavailable" — do not start it). Run `cd frontend && pnpm test` if frontend is in scope.
- CI: `gh run list --branch main --limit 5` if `gh` is available; otherwise "CI status unknown".
- Criteria that need a manual or live action (real Wikidata sync, `curl` on a running API, a screenshot): do not perform them;
  mark them **needs manual check** and give me the exact command to run.
- Quote evidence precisely: `file:line`, test name, command + the relevant lines of its output (pass/fail counts, errors).

## 4. Specialist reviews (when relevant)

- **schema-reviewer** subagent if `backend/migrations/`, `adapters/db/`, ORM models or repositories changed in scope. Give it the
  commit range and the list of changed files; ask it for read-only findings.
- Launch the relevant ones in parallel, tell them the review is read-only, and merge their BLOCKER/MAJOR findings into the
  report (credit the agent). Do not ask them to fix anything.

## 5. Check deviations and drift

- **CLAUDE.md principles**: facts only, everything shown rests on sources (summary built from displayed passages only,
  quotes verbatim, conclusion computed by code — ADR-0010), traceability (revisions on versioned writes, `engine`/`engine_version`/`prompt_version` on ML outputs),
  `is_searchable` filtering on read routes, two data layers, original-language quotes.
- **TDD**: the step's tests were written before the code (red shown in the session or the commits, then green); every
  acceptance criterion has a test or a stated manual check; no production code without a test that asks for it.
- **Conventions**: hexagonal imports, mypy strict / no bare `type: ignore`, config only via `Settings`, secrets as `SecretStr`,
  app connects as `paroles_app` (no owner fallback), attribution only via `attribution_names()` and official IDs, date precision
  via `start_display()`/`end_display()`, English code / French docs and UI, Conventional Commits, tests never hit real APIs,
  no new dependency without justification (check `pyproject.toml` / `package.json` diffs), no edits to applied migrations,
  `lib/api` or locked test splits.
- **Public repo hygiene**: secrets, real e-mails/IPs, personal data, full press texts, audio, fixtures without a README.
- **Doc drift**: docs that the change made wrong or incomplete (`CLAUDE.md` commands and map, `docs/03-architecture.md`,
  `docs/04-quality.md`, `docs/ops/dev.md`, `.env.example` keys vs `Settings`, `Makefile help`, ADR index), missing ADR for a
  decision taken in the code, step done but not ticked (or ticked but not done), roadmap text that no longer matches reality.

## 6. Report (in this order, concise, no padding)

1. **Scope** — as resolved in §1.
2. **Done / not done** — table: item (step/session + criterion) · status (✅ done · ⚠️ partial · ❌ not done · 🔍 needs manual
   check) · evidence. Every ✅ has evidence; no evidence = not ✅.
3. **Commands run** — each command, pass/fail, key numbers; and what was not run and why.
4. **Weak points by importance** — BLOCKER (breaks a principle, loses data, security, wrong on prod) → MAJOR (likely bug, missing
   test for a criterion, fragile design) → MINOR. Each: what, where (`file:line`), why it matters, suggested fix (as text only).
5. **Deviations from CLAUDE.md** — rule broken · where · severity.
6. **Doc drift** — doc · what is wrong · what it should say.
7. **Specialist reviews** — summary of schema-reviewer findings, or "not needed: <reason>".
8. **Decisions you must take** — numbered, each with the options, my recommendation and what it blocks. Include: whether the
   phase/step can be ticked, open questions the prompts left to the maintainer, trade-offs found in the code, ADRs to write.
9. **Suggested next actions** — short ordered list (e.g. a follow-up session prompt to run with `/step`), nothing executed.
