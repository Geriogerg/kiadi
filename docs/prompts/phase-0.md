# Phase 0: prompts for Claude Code (native Windows + Git Bash)

> **Note (2026-12-02, ADR-0010)**: these prompts are kept as they were run. Since then, the political family, the balance grid (`test_balance_grid`) and the `neutrality-reviewer` subagent have been removed, and TDD is the working method. A retrospective must not treat those parts as criteria.

How to use: for each session, `/clear` → plan mode (Shift+Tab) → paste the block → review the plan → accept → let it work →
check **Done when** yourself → commit. One session ≈ 30–90 min. Tonight's target: sessions 0.0 → 0.3.

Common context (already in CLAUDE.md, repeated for safety): native Windows 11, Git Bash shell, Docker Desktop.
Postgres runs in Docker; API and web run natively for fast reload.

---

## Session 0.0: orientation (no code)

```
Read CLAUDE.md, docs/01-hypotheses.md, docs/03-architecture.md (especially §3.2, §3.4, §3.6, §3.7),
docs/04-quality.md, docs/05-roadmap.md (Phase 0: S00, S01, S02) and docs/adr/0009-deux-couches-de-donnees.md.
Do NOT write any code or files yet.
Then answer in a short list:
1. The non-negotiable principles in your own words.
2. The hexagonal layer rules and how they are enforced.
3. What "two data layers" means for the data model.
4. Anything in the docs that is contradictory, ambiguous, or a bad idea for Phase 0.
5. Confirm you can run `bash scripts/check-env.sh` and show its output.
```

## Session 0.1: Python backend skeleton and tooling (S00, part 1)

```
Phase 0, sub-step 0.1 (part of roadmap S00). Plan first, then implement.
Environment: native Windows 11, Git Bash shell. Everything (scripts, Makefile recipes) must work in Git Bash on Windows
AND on Linux CI. Use forward slashes. The venv python is backend/.venv/Scripts/python.exe on Windows. Keep the existing
.gitattributes (LF), .gitignore, .vscode/*, scripts/*.

Goal: a minimal but professional Python backend skeleton in backend/, with strict tooling passing.
- backend/pyproject.toml using the config in docs/04-quality.md §4.3 (ruff, mypy strict + pydantic plugin, pytest markers,
  coverage, import-linter contracts). requires-python ">=3.13,<3.14". Package "paroles", src layout,
  console script `paroles = "paroles.cli.main:app"`.
- Dependencies now ONLY: fastapi, uvicorn[standard], pydantic, pydantic-settings, sqlalchemy[asyncio], psycopg[binary,pool],
  structlog, typer. Dev group: pytest, pytest-asyncio, pytest-cov, hypothesis, mypy, ruff, import-linter, pre-commit.
  Use `uv add` so uv.lock is created. No ML dependencies.
- backend/src/paroles/ with __init__.py in: domain, ports, application, adapters/{db,ml,sources,archive,queue}, pipelines,
  api, worker, cli, community — each with a one-line docstring of its responsibility (docs/03-architecture.md §3.2).
- paroles/settings.py: pydantic-settings Settings (env prefix PAROLES_, .env support): env (dev|test|prod),
  database_url (SecretStr), log_level, api_cors_origins (list[str]). Cached get_settings().
- paroles/logging.py: structlog JSON + processor redacting keys containing key/token/password/secret.
- paroles/cli/main.py: Typer app with a `version` command.
- Complete .env.example at repo root (placeholders only). Extend .gitignore if needed.
- Tests: tests/unit/test_settings.py (env loading, secret hidden in repr), tests/unit/test_logging_redaction.py.
Do not create the API, Docker or frontend yet.
Done when: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports && uv run pytest`
passes — show the output. Commit (Conventional Commits).
```

## Session 0.2: database, API, Makefile (S00, part 2)

```
Phase 0, sub-step 0.2 (part of roadmap S00). Plan first. Native Windows + Git Bash (see CLAUDE.md "Dev environment").

Goal: Postgres in Docker, API running natively, /healthz checking the DB for real.
- docker-compose.yml at repo root:
  - db: image pgvector/pgvector:pg18 (verify the tag exists; otherwise propose the closest official pgvector image for PG 18),
    named volume, healthcheck (pg_isready), port 5432 (POSTGRES_PORT override), credentials from .env. Runs by default.
  - api and worker: build from backend/Dockerfile (uv-based, non-root), under compose profile "full" only (CI / prod-like runs).
- paroles/adapters/db/session.py: async SQLAlchemy engine + session factory from Settings (no models yet).
- paroles/api/app.py: create_app() factory, CORS from settings, request logging with request_id,
  GET /healthz -> {"status":"ok","db":"ok"} or 503 {"status":"degraded","db":"error"} after a real SELECT 1.
  Errors as application/problem+json (RFC 9457) via a small handler module.
- `paroles worker-placeholder` Typer command (logs "worker alive" every 30 s).
- Makefile (must work with GNU make in Git Bash on Windows and on Linux): help (default), db (compose up -d db --wait),
  db-down, api (uv run uvicorn paroles.api.app:create_app --factory --reload --port 8000, from backend/), worker,
  up-full (compose --profile full up -d), down, logs, test (fast: -m "not slow and not integration and not ml and not live"),
  test-int, lint, fmt, typecheck, psql.
- .vscode/tasks.json with tasks "db", "api", "web" (web can be a placeholder until 0.3).
- Add testcontainers[postgres] and httpx (dev, justify). tests/integration/test_healthz.py starts pgvector Postgres via testcontainers
  (works with Docker Desktop on Windows; document any needed env var in docs/ops/windows.md) and checks ok and db-down paths.
Done when: `make db`, then `make api` in another terminal, `curl -s localhost:8000/healthz` -> ok; stopping db -> 503
(if 5432/8000 are taken: POSTGRES_PORT in .env, `make api API_PORT=8001`; see docs/ops/windows.md);
make lint, make test, make test-int pass. Show outputs. Commit.
```

## Session 0.3: frontend skeleton (S00, part 3)

```
Phase 0, sub-step 0.3 (part of roadmap S00). Plan first. Native Windows + Git Bash.

Goal: a Next.js 16 frontend in frontend/, strict and minimal, running natively with `pnpm dev`.
- Create with pnpm (latest Next.js 16, App Router, TypeScript, ESLint, Tailwind, src/ dir).
- tsconfig: strict, noUncheckedIndexedAccess, exactOptionalPropertyTypes.
- Prettier (+ eslint-config-prettier), Vitest + @testing-library/react with one component test.
- Scripts: dev, build, start, lint, typecheck (tsc --noEmit), test, format.
- src/i18n/fr.ts holds ALL UI strings (app name placeholder + a neutral tagline respecting CLAUDE.md principles).
- Home page: app name, one neutral sentence, link "Méthodologie" (placeholder page).
- src/lib/api/README.md: generated from OpenAPI later — do not edit by hand.
- next.config.ts: output "standalone". A `web` service in docker-compose.yml under profile "full" only.
- Makefile: `web` (pnpm dev), include frontend lint/typecheck in `make lint`. Update .vscode/tasks.json "web".
Then ask the neutrality-reviewer subagent to review src/i18n/fr.ts and the home page; apply BLOCKER / SHOULD FIX.
Done when: http://localhost:3000 renders, make lint and pnpm test pass. Commit.
```


## Session 0.4: pre-commit, CI, licences (end of S00)

```
Phase 0, sub-step 0.4 (end of roadmap S00). Plan first.
- .pre-commit-config.yaml per docs/04-quality.md §4.5 (ruff, standard hooks, gitleaks, local mypy, import-linter,
  frontend lint+typecheck). Run `pre-commit autoupdate`, install, run on all files, fix findings. Must work in Git Bash on Windows.
- .github/workflows/ci.yml (ubuntu-latest): backend (uv sync --locked, ruff, mypy, lint-imports, pytest incl. integration
  via testcontainers) and frontend (pnpm install --frozen-lockfile, lint, typecheck, test). Current major versions of actions; concurrency cancel.
- LICENSE: full AGPL-3.0 text. DATA_LICENSE.md summarizing docs/10-licensing.md. SPDX header on Python source files.
- README.md (French): pitch, principles, quick start on Windows (scripts/setup-windows.ps1, make db, make api, make web), links to docs/. "Work in progress".
- Verify Claude Code hooks: editing a .py triggers formatting; writing to .env is blocked (attempt it, show the block, don't bypass).
- Tick S00 in docs/05-roadmap.md "Suivi".
Done when: `pre-commit run --all-files` is clean; CI green after I push. Commit.
- The repo is public: add CONTRIBUTING.md (French; DCO sign-off `git commit -s`, Conventional Commits, how to run checks),
  CODE_OF_CONDUCT.md (Contributor Covenant), SECURITY.md (report via GitHub private vulnerability reporting, no public issues
  for security), .github/ISSUE_TEMPLATE/ (bug, feature, source-correction) and a pull request template with the checklist
  "tests pass / docs updated / ADR if structural / neutrality-reviewer run if UI or prompts changed".
- CI: add a gitleaks job on every push and PR.
```

## Session 0.5: domain model (S01, part 1)

```
Phase 0, sub-step 0.5 (roadmap S01 part 1). New branch phase0/domain. Plan first; tests FIRST for the state machine.
Goal: pure domain layer — no SQLAlchemy, no I/O. Read docs/03-architecture.md §3.4, §3.6, §3.7 and ADR-0009.
- domain/ids.py: typed IDs (NewType over UUID) + small tested uuid7 generator
  (Python 3.13 has no uuid.uuid7(); no new dependency; DB default is PG 18 uuidv7(), see docs/03-architecture.md §3.4).
- domain/enums.py: StrEnum for every enum in §3.4 and §3.7, incl. data_layer (curated|community), verification_level
  (official, auto_verified, quote_found_unrated_source, unverifiable, human_verified, pending, rejected), visibility, source_kind,
  publisher_kind, trust_tier, stance_label, contribution_kind, contribution_status, check_kind, check_result,
  report_category (+ private_person, fake_or_deepfake), person_status, speaker_role, attribution_status.
- domain/entities.py: frozen slotted dataclasses: Person, Publisher, Source, Statement, Passage, Contribution, VerificationCheck, AppUser.
  Invariants: Statement.is_direct_quote is True; language looks like BCP-47; community Statement has a contributor; AV needs start_ms < end_ms.
- domain/contribution.py: pure state machine (§3.6) + decide_publication(layer, trust_tier, checks) -> (status, verification_level, visibility)
  implementing the ADR-0009 matrix exactly.
- domain/errors.py: DomainError hierarchy.
Tests: hypothesis property tests over (state, event); one table-driven test per ADR-0009 matrix row; invariant tests.
Done when: make lint && make test pass, domain/ coverage >= 95%. Commit.
```

## Session 0.6: ORM and initial migration (S01, part 2)

```
Phase 0, sub-step 0.6 (roadmap S01 part 2). Plan first.
- Add alembic + pgvector (python) deps (justify). backend/alembic.ini + migrations/ using the async engine from Settings.
- adapters/db/models.py: SQLAlchemy 2 typed ORM for EVERY table in docs/03-architecture.md §3.4 + §3.7 additions
  (layer, language, country_codes, person.status, created_by; user_stats as TODO view). uuid PKs, timestamptz, JSONB, text[],
  halfvec(1024) passage.embedding, tsvector passage.tsv, enum columns as text + CHECK
  constraints generated from the domain StrEnums (no native Postgres ENUM types, see docs/03-architecture.md §3.4).
- Migration 0001_initial: extensions vector, unaccent, pg_trgm; FTS config `paroles_fr` (french + unaccent); all tables, FK indexes,
  GIN on passage.tsv, btree (person_id, spoken_at); HNSW deferred to S07 (TODO comment).
- adapters/db/mappers.py: ORM <-> domain (domain stays ORM-free; import-linter passes).
Then ask the schema-reviewer subagent; apply findings.
Tests (integration): upgrade head -> downgrade base -> upgrade head on fresh testcontainer; every enum round-trips;
`paroles_fr` unaccents ("élysée" matches "elysee").
Done when: make lint, make test, make test-int pass. Commit.
```

## Session 0.7: version history, audit, robot accounts (S01, part 3)

```
Phase 0, sub-step 0.7 (roadmap S01 part 3). Plan first.
- ports/repositories.py: Protocols PersonRepository, SourceRepository, StatementRepository, ContributionRepository, UnitOfWork.
- adapters/db/repositories.py: for versioned entities (person, publisher, source, statement, speaker_attribution) every create/update
  writes a `revision` row (full JSON snapshot, number, author_id, contribution_id, reason) in the SAME transaction; missing author/reason raises.
- audit_event writer for sensitive actions.
- Migration 0002: role paroles_app, least privilege; REVOKE UPDATE, DELETE on revision and audit_event. App-role DSN in Settings + .env.example (optional at first; needed by the application since session 0.10).
- Idempotent `paroles admin seed`: bot users bot:vie-publique, bot:an, bot:podcast.
Tests (integration): update -> revision 2 with author+reason; as paroles_app UPDATE revision fails; seed twice -> no duplicates;
public-read helper never returns hidden rows.
Ask schema-reviewer. Tick S01. Commit, push, PR.
```

## Session 0.8: registry (S02, part 1)

Before: fill `data/registry/persons.yaml` with ~5 people, at least one per partisan family (template already in the file).

```
Phase 0, sub-step 0.8 (roadmap S02 part 1). New branch phase0/registry. Plan first.
- Pydantic schemas for data/registry/persons.yaml (qid ^Q[1-9]\d*$, display_name, family enum, in_mvp_scope, country_codes default ["FR"],
  overrides{match_aliases, affiliations}) and data/registry/publishers.yaml (domain, name, kind, trust_tier, allowlisted_for_av, license).
  Loader with clear errors (file + entry + field).
- publishers.yaml already lists vie-publique.fr and assemblee-nationale.fr — validate them.
- test_balance_grid: fails if a partisan family has fewer than N persons (non_partisan has no minimum); N from settings
  (default 4; it was 1 until the list reached 30 persons).
- `paroles registry validate` CLI.
Done when: validate passes on my file, tests green. Commit.
```

## Session 0.9: Wikidata sync (S02, part 2)

```
Phase 0, sub-step 0.9 (roadmap S02 part 2). Plan first.
- ports/person_directory.py + adapters/sources/wikidata.py: one SPARQL query per batch of QIDs: fr+en labels, aliases,
  P27 citizenship (-> ISO codes), P102 parties with P580/P582, P39 positions with dates, French National Assembly member ID
  (find the correct property and cite where you verified it; if unsure keep it optional with a TODO — do not guess).
  httpx + tenacity backoff, descriptive User-Agent with contact URL, raw responses cached under data/cache/wikidata/ (gitignored).
- application/registry.py: sync use case — create/update Person (layer=curated, status=active, created_by=bot) and person_affiliation,
  revisions only on actual change.
- `paroles registry sync [--dry-run]` printing a diff summary.
Tests: parser on recorded SPARQL JSON fixture (no network); idempotency integration test; @pytest.mark.live test skipped by default.
Notes: names are also read under Wikidata's language code "mul"; the sync runs as the bot account bot:registry
(created by `paroles admin seed`); affiliations are part of the person and of its revisions.
Done when: real sync creates N persons with affiliations; rerun = 0 changes. Tick S02. Commit, push, PR.
```

## Session 0.10: Phase 0 cleanup

```
Phase 0 cleanup, session 0.10. New branch phase0/cleanup. Plan first.
1. Delete CADRAGE.md (docs/ is the single source of truth); fix any references to it.
2. Date precision: add start_precision/end_precision (enum day|month|year, from Wikidata time precision 11/10/9) to person_affiliation;
   migration; display helpers must never show a fake day/month. Tests.
3. Aliases: split into `search_aliases` (Wikidata, unfiltered, search only) and `match_aliases` (curated in persons.yaml overrides only).
   Document in CLAUDE.md and docs/03-architecture.md that automatic speaker attribution may use ONLY display_name, match_aliases
   and official IDs (AN acteurRef, etc.). Tests.
4. Dev runs as least privilege: the app/API/tests connect as paroles_app; migrations and seed run as owner. Update .env.example keys
   (placeholders only), Makefile, docs/ops/windows.md. All tests must pass under paroles_app.
5. Replace the synthetic Wikidata fixture with a real recorded response for 2-3 QIDs. Clarify in CLAUDE.md: Wikidata (CC0, public figures)
   and Etalab-licensed excerpts are allowed in fixtures; forbidden are secrets, contributors' personal data, copyrighted full texts/audio.
6. Create docs/legal/retention.md from the retention table in docs/08-legal-checklist.md (marked "à valider par un juriste").
7. Node 24 everywhere in docs.
Notes: the branch starts from phase0/registry (main held no code yet). The cached Wikidata responses do not hold the precision,
so migration 0005 marks existing dates as known to the year and the next `paroles registry sync` reads the real precision.
.env.example is edited by the maintainer (Claude Code may not read or write .env files).
Done when: make lint, make test, make test-int pass; CI green; open a PR to main.
```
