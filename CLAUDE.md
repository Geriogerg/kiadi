# CLAUDE.md — paroles

Open, collaborative platform that indexes **real, sourced public statements** of public figures (France first, international later) and lets users test a
*hypothesis* ("X supports Y") against them. Retrieval + stance classification; results show sourced quotes "for" and "against"
and a percentage conclusion (ADR-0010).
**Current direction (2026-12-15, ADR-0030): a working product WITHOUT an LLM first, tested locally.** From S32, stance comes from the
local NLI model; the LLM summary and Mistral are off until the "LLM layer" after the MVP; no paid service and no server
(S17b) until the product works on the maintainer's Mac and S08b is measured. **Community first (2026-12-16, ADR-0031)**: V2
comes right after S32, tested locally with the maintainer as a contributor; community datasets enter by an adapter (pull
request) or an uploaded entry file (S37). Order: S32 → S19 → S20 → S21 (with tweets) → S24 → S25 → S37 → S22 → S35 → S36
(redesign, ADR-0042) → S08b → S17b, legal checklist, S18 → LLM layer (with S23) → V3 (`docs/05-roadmap.md`).
Project codename: `paroles` (final name TBD).

## Non-negotiable principles (read before every task)

1. **Facts only.** Only verbatim words of the person, always linked to an original source (+ timestamp for audio/video).
   A journalist's paraphrase is NEVER a quote. `statement.is_direct_quote` is always true.
2. **Everything shown rests on sources** (ADR-0010). A search result has a "Pour" and a "Contre" column of sourced passages,
   and a conclusion. A summary is postponed to the LLM layer (ADR-0030); when it comes back, it is written by the LLM from the
   displayed passages ONLY: each sentence points to the passages it rests on, and any text in quotation marks must appear
   verbatim in a passage (checked in code, else not shown).
   The conclusion (e.g. "75 % pour, 9 passages sur 12") is computed by code from the stance labels, never by the LLM.
   Political neutrality (balance grid, fairness metrics, wording review) is postponed: do not add it back unless asked.
3. **Full traceability.** Every statement → source URL, archive, contributor (bot or human), revision history with reasons.
   Every ML output stores `engine`, `engine_version`, `prompt_version`.
4. **Two data layers** (ADR-0009): `curated` (our bulk imports) and `community` (user contributions). Same pipeline, same schema.
   Community content is published with its verification label and contributor (`@handle`). Content whose automatic check
   **contradicts** it (quote absent from a readable source, ASR mismatch) is NEVER public. No source URL, uploaded media files or
   private individuals → rejected. `passage.is_searchable` (public AND not `unverifiable`) is the default search: every search
   and list filters on it. Only the opt-in "include unverifiable" search filters on `visibility = 'public'` instead.
5. **Multilingual by design**: quotes are always shown in their original language (`statement.language`); machine translations
   are labeled and never used as quotes.

## Public repository

- The GitHub repository is PUBLIC from day one: everything committed is public forever (including history).
  Never commit secrets, API keys, real e-mails/IPs, personal data of contributors or private individuals, raw corpora,
  audio/video, full broadcast transcripts or full press articles.
- Test fixtures may hold: Wikidata data about public figures (CC0), short excerpts of Etalab-licensed texts
  (vie-publique.fr, Assemblée nationale), and synthetic data. They never hold secrets, contributors' personal data,
  copyrighted full texts or audio. Each fixture folder has a README saying where its data comes from.
- Never put personal information about contributors or annotators in the repo (use pseudonyms in DATASHEET.md).

## Dev environment (maintainer)

**macOS** (since 2026-12-04; Windows is no longer supported), VS Code, Docker. Postgres runs in Docker (`make db`);
API (`make api`) and web (`make web`) run natively for fast reload; `make up-full` runs everything in Docker (CI/prod-like).
All scripts and Makefile recipes must work on macOS AND on Linux CI: POSIX sh, LF line endings (`.gitattributes`);
venv python at `backend/.venv/bin/python`. Setup, seed dataset rebuild and pitfalls: `docs/ops/dev.md`.
Phase 0 prompts (written for the former Windows machine): `docs/prompts/phase-0.md`.
Config lives in `.env` (copy of `.env.example`; app variables prefixed `PAROLES_`). Use `127.0.0.1`, not `localhost`, in
`PAROLES_DATABASE_URL`. Two database roles, also in dev: `PAROLES_DATABASE_URL` is the owner (migrations, seed only);
`PAROLES_APP_DATABASE_URL` is the restricted role `paroles_app` used by the API, the worker, the imports and the tests.
There is no fallback to the owner: without it the application refuses to start. `make migrate` applies the migrations
and lets the role log in. Reports and reply requests need `PAROLES_PII_KEY` (a Fernet key; without it `POST /v1/reports`
and `POST /v1/replies` answer 503); accounts (S19) need it and `PAROLES_AUTH_SECRET` (else the account routes answer
503). Mail is `PAROLES_MAIL_BACKEND=console` in dev (nothing is sent; a sign-in link is printed by `make api`); production
also needs smtp and `PAROLES_PUBLIC_SITE_URL` in https. The site and the API share the host `localhost` in dev, or
the session cookie does not follow. The legal pages read
`SITE_PUBLISHER`, `SITE_PUBLICATION_DIRECTOR`, `SITE_HOST`, `SITE_CONTACT_EMAIL` at build. Busy ports: `POSTGRES_PORT` / `API_PORT` in `.env`, `make api API_PORT=8001`. Native API via
`make api`. `make api` and `make up-full` are alternatives, not both on the same port. Real data stays out of git: `data/raw/` (archives), `data/seed/` (converted
seed dataset), `data/cache/` (Wikidata responses).

## Stack (versions pinned by `backend/uv.lock` and `frontend/pnpm-lock.yaml`)

- Python 3.13, uv, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + Alembic, psycopg 3, a task queue in Postgres (`pipeline_step`, ADR-0034; Procrastinate, ADR-0006, not installed), Typer CLI, structlog,
  cryptography (Fernet: e-mail addresses encrypted at rest, ADR-0027); mail through stdlib smtplib behind a port;
  sentry-sdk (errors to GlitchTip, as a plain client that collects nothing) and prometheus-client (`/metrics`), ADR-0028
- PostgreSQL 18 + pgvector (halfvec 1024, HNSW) + French FTS (`paroles_fr` config, unaccent)
- ML (behind ports): Qwen3-Embedding-0.6B / BGE-M3, bge-reranker-v2-m3, local NLI (mDeBERTa-v3 XNLI) for the stance in
  the MVP (S32, ADR-0030: `PAROLES_STANCE_ENGINE=nli`, `PAROLES_SUMMARY_ENGINE=none` by default; a Mistral key alone
  turns nothing on; training-data licence to settle before going public); Mistral Small (stance and summary,
  structured output) kept in the code but off until the LLM layer; after the MVP: Voxtral (ASR + diarization, Mistral API)
  for audio sources (ADR-0011)
- Data sources: MVP = Assemblée nationale plenary records (17th, 16th and 15th legislatures; ADR-0040), statements added by
  hand by the maintainer (S33), tweets added by their URL and read through oEmbed since S21 (X only, ADR-0030,
  ADR-0034 point 14) and files of entries an importer uploads (S37, ADR-0037); vie-publique and audio after the MVP
- Frontend: Next.js 16 (App Router), React 19, TypeScript strict, Tailwind (shadcn/ui planned, not installed: ADR-0023),
  types generated from OpenAPI; Vitest + Testing Library, Playwright + axe
- Ops: Docker Compose, GitHub Actions (CI only, `ci.yml`); error reports to GlitchTip and LLM traces to Langfuse (EU) when
  their settings are set (S16, ADR-0028; no text ever leaves); S17 (ADR-0029): one EU VPS with Docker Compose and Caddy,
  a release tag deploys the password-protected staging (API image on GHCR), daily jobs by a systemd timer, backups
  encrypted with age and sent by rclone to object storage, `make demo` without any key; the server itself (S17b) waits
  for a product that works locally (ADR-0030)

## Repository map

```
backend/src/paroles/{domain,ports,application,adapters/{db,ml,sources,mail,observability,crypto.py},api,cli}
  (planned, not created yet: adapters/archive (Wayback, S17b), pipelines, community; docs/03-architecture.md §3.2)
backend/tests/{unit,integration,contract,fixtures,live,ml}   backend/migrations/
frontend/src/{app,components,lib/api (GENERATED),i18n/fr.ts}   frontend/tests/{unit,e2e}   backend/tests/e2e_server.py (test API for e2e)
data/registry/{persons,publishers,topics}.yaml   data/{raw,seed,cache,snapshots}/ (git-ignored)   scripts/ (setup, checks)
notebooks/ (exploration only, never imported by src, committed without outputs)
docs/ (architecture, roadmap, adr/, ops/, legal/, schemas/ …)   docs/prompts/phase-0.md (session prompts)
docs/methodology.md (PUBLIC text of the site's /methodologie page, rendered at build; French, plain words)
docs/legal/pages/*.md (PUBLIC text of /mentions-legales, /confidentialite, /cgu, /contact-dsa, rendered at build; drafts for a lawyer)
evals/datasets/<version>/ (eval set, test.jsonl locked)   evals/annotation/{GUIDE.md,label_studio.xml}   data/annotation/ (git-ignored)
evals/configs/{*.yaml,stance/,topics/} (one system each)   evals/results/ (dated JSON runs, LEADERBOARD.md generated)
data/demo/ (git-ignored: the demo dump, downloaded or made)
Makefile   docker-compose.yml (db by default; api/worker under profile "full")   backend/Dockerfile
deploy/security.caddy (what the proxy adds: HSTS, body cap, no public /metrics; tested in a real Caddy)
docker-compose.prod.yml (the server: db, migrate, api, web, caddy; ops and backup under profile "ops")
deploy/{Caddyfile,env.example,remote-deploy.sh (forced command of the deploy key),daily.sh,systemd/,journald.conf}
deploy/backup/{Dockerfile,backup.sh (backup | plan | restore | demo-dump),demo-tables.txt}
docker-compose.demo.yml + scripts/demo.sh (make demo, own project paroles-demo)   .github/workflows/{ci,stack,deploy}.yml
```
Details: `docs/03-architecture.md` (data model §3.4, API §3.5), `docs/04-quality.md`.
Data entry contract: `docs/11-format-entree.md` (format `paroles.statement/1`, ADR-0011). Every statement enters as one
entry of this format through `paroles import`; a source is an adapter that produces entries, never a writer to the database
(an import-linter contract forbids `paroles.adapters.sources` to import `adapters.db`, `application`, `sqlalchemy`, `psycopg`).

## Commands

| Task | Command |
|---|---|
| Install | `cd backend && uv sync --all-groups` · `cd frontend && pnpm install` |
| Run stack | `make db`, `make migrate` and `make seed` (first time and after a new migration), `make models` (once: the model weights; `make api` runs offline, `HF_HUB_OFFLINE=1`), then `make api` (:8000, `API_PORT=` to change) and `make web` (open http://localhost:3000, the origin CORS allows; the browser calls the API at `NEXT_PUBLIC_API_URL`, set by `make web`; the Next server, for the pages it renders itself, at `API_INTERNAL_URL` if set) in separate terminals · `make up-full` (all in Docker, instead of `make api`) · `make down` · `make help` · `make demo DEMO_VERSION=vX.Y.Z DEMO_DUMP=… DEMO_SHA256=…` (then just `DEMO_VERSION`; `make demo-down`; `docs/ops/demo.md`) |
| Tests (fast) | `make test` (= `uv run pytest -m "not slow and not integration and not ml and not live and not stack"`) |
| Tests (all CI) | `make test-int` (= all except `ml`/`live`/`stack`, starts Postgres via testcontainers) · `make test-stack` (builds the production images and runs them; minutes, CI `stack.yml`) · frontend `pnpm test` · e2e `make e2e` (= `cd frontend && pnpm e2e`: Playwright builds the web app and starts it with a test API on testcontainers and fake models; needs Docker, and once `pnpm exec playwright install chromium`) |
| Lint/type | `make lint` (ruff check, ruff format --check, mypy --strict, lint-imports, eslint, tsc) · `make fmt` |
| DB | `make migrate` (migrations, then enables the `paroles_app` role with the password of `PAROLES_APP_DATABASE_URL`; both as the owner) · `make seed` (bot accounts, as the owner) · new migration: `cd backend && uv run alembic revision --autogenerate -m "..." --rev-id 000N` (always review the diff; a test fails if models and migrations drift) |
| API client | `make gen-api` (export the OpenAPI document to `docs/schemas/openapi.json`, then regenerate `frontend/src/lib/api`; commit both with the API change: a backend test and the CI compare them) |
| Eval set (S08) | `make annotate` (Label Studio, local) · `uv run paroles eval build-pool \| export-ls \| import-ls \| gold \| agreement \| split --dataset ../evals/datasets/v1` (`docs/ops/annotation.md`) |
| Eval | Retrieval (S09): `uv run paroles eval retrieval --config ../evals/configs/<x>.yaml --dataset ../evals/datasets/v1 [--split dev]` → `evals/results/` + `LEADERBOARD.md` (`docs/ops/eval-retrieval.md`) · `uv run paroles eval leaderboard --results ../evals/results` · Stance (S10): `uv run paroles eval stance --config ../evals/configs/stance/<x>.yaml (--dataset ../evals/datasets/v1 [--split dev] \| --cases tests/fixtures/stance/smoke.jsonl [--cassette F [--record]])` (`docs/ops/eval-stance.md`; Mistral runs are paid, NLI needs `--extra ml`) · Themes (S14): `uv run paroles eval topics-sample \| topics-import \| topics --dataset ../evals/datasets/topics_v1` (`docs/ops/eval-topics.md`) |
| Registry | `cd backend && uv run paroles registry validate` (checks `data/registry/*.yaml`) · `uv run paroles registry sync [--dry-run] [--refresh]` (persons.yaml + Wikidata → database; needs `make migrate` and `make seed`) |
| Vectors, search | `uv sync --all-groups --extra ml` (torch, transformers; not in CI) · `uv run paroles index embed [--model] [--device auto] [--replace]` · GPU machine: `index export-texts` → `index embed-file` → `index import-vectors` (`docs/ops/gpu-batch.md`) · `uv run paroles search Q… "hypothesis"` · `uv run pytest -m ml` (real models, local) · `uv run python ../scripts/explain_search.py` · themes: `uv run paroles topics assign [--threshold] [--arbitrate --budget-eur N]` (after each import; labels the passages from their stored vectors; `--arbitrate` is paid) |
| Accounts (S19) | sign up at `/inscription`, open the link `make api` prints · `/compte` (export, deletion, the public profile shown or hidden: `POST /v1/account/profile`, S25) · `uv run paroles admin delete-account HANDLE_OR_ID --as MODERATOR` (an anonymization; replays a deletion after a restore, `docs/ops/restore.md`) (`docs/ops/dev.md`, « Comptes ») |
| Contributions (S20, S24) | signed in, `/contribuer` (three steps), `/contribuer/personne`, `/compte/contributions[/{id}]` (followed live), `/contributeur/HANDLE` (public profile), `/contribuer/regles` (`docs/contribuer.md`); the API: `POST /v1/contributions`, `POST /v1/persons`, `GET /v1/contributions[/{id}]`, `POST /v1/contributions/{id}/withdrawal`, `POST /v1/contributions/{id}/appeal` (S25c: contest a moderator's decision once, within six months, from the contribution's page), `POST /v1/account/terms`, `GET /v1/users/{handle}` (curl recipe: `docs/ops/dev.md`, « Contributions ») · S21: `make worker` (= `uv run paroles contributions work [--once]`) reads each waiting proposal's source (a tweet through oEmbed), then publishes, refuses or holds it (`docs/ops/dev.md`, « Vérification des contributions ») · `uv run paroles eval verification --config ../evals/configs/verification/verbatim.yaml --dataset ../evals/datasets/verification_text_v1 --split dev` (`docs/ops/eval-verification.md`) |
| Moderation (S15, S25) | `uv run paroles admin add-moderator HANDLE` (once; asks for the address the account signs in with) · site (S25): sign in with that address, then `/moderation` (held contributions: read the kept copy again, approve with the attestations asked, or refuse; proposed persons: read the Wikidata item, accept a human's under one of its labels, or refuse; both reasons each time; S25c: the counts of each section, appeals of hidden statements (`/moderation/recours/[id]`: restore or uphold), reports (`/moderation/signalements`, `/moderation/signalement/[id]`: read the notice, then hide, remove for a legal reason or reject), readers' feedback (`/moderation/retours`: kept or dismissed once); S37: batches of entries (`/moderation/lot/[id]`: the sample, contradicted lines first, then accept or refuse the whole batch, withdraw an accepted one, restore it or uphold its withdrawal); S35b: entries an import held (`/moderation/import/[id]`: before and after, then approve or refuse; run `index embed` and `topics assign` after an approval)) · `moderation notify-pending` (mails the decisions a mail server did not take, to contributors and notifiers; daily) · `uv run paroles moderation queue [--status] [--category]` · `moderation show REPORT --as HANDLE` · `moderation hide\|restore\|remove-legal STATEMENT --as HANDLE --facts "…" --ground "…" [--report ID]` (refused without both reasons) · `moderation reject REPORT --as … --facts … --ground …` · `moderation acknowledge-pending` · `moderation reply show\|verify --means "…"\|publish\|refuse --reason "…" REPLY --as HANDLE` (`docs/ops/dev.md`) |
| Ops (S16, S17) | `uv run paroles ops costs [--month YYYY-MM]` (LLM spend from `llm_usage`) · `ops budget-alert` (one mail a month from 80 % of the budget; daily in production) · `ops rotate-pii-key [--dry-run]` (after moving the former key to `PAROLES_PII_OLD_KEYS`) · `ops purge [--dry-run]` (retention) · `make audit` (known vulnerabilities of both lock files) (`docs/ops/dev.md`) · S17: deploy = push a tag `vX.Y.Z` (`docs/ops/deploy.md`; a migration must keep the previous release working) · restore: `backup.sh restore latest` in the `backup` service (`docs/ops/restore.md`) |
| Import | `uv run paroles import FILE --as bot:an [--dry-run]` (maintainer only; validates the whole file, then the persons) · S37 (route B): `uv run paroles admin add-importer\|remove-importer HANDLE`; the importer, signed in, sends a file at `/importer` (`POST /v1/imports?licence=…`), `make worker` checks its sample, a moderator decides it at `/moderation/lot/[id]` (`docs/ops/dev.md`, « Lots d'entrées ») · `uv run paroles export --out FILE` · `uv run paroles data schema` (JSON Schema of the format) · from S04: `uv run paroles adapt an --zip PATH --out ../data/seed/an-17.jsonl` · S37b (route A, ADR-0038): an adapter proposed by pull request (guide and review checklist: `docs/11-format-entree.md` §11.10; model to copy: `paroles adapt exemple --csv tests/fixtures/exemple/debats.csv --out FILE`, an invented source), run under its own bot after `uv run paroles admin add-bot bot:<source>`; each commit of an outside pull request is signed off (`git commit -s`, CI job `dco`, `scripts/check-dco.sh BASE HEAD`) · `uv run paroles segment` (cuts into passages the statements that lack current ones; the import cuts those it writes) |

## Code conventions

- Code, identifiers, comments, docstrings, commit messages: **English**. UI strings, methodology, `docs/`: **French**.
- Hexagonal: `domain` imports nothing internal; `application` uses `ports` only; `api` never imports `adapters.ml` (enforced by import-linter).
- mypy `--strict` must pass; no bare `# type: ignore` (always `[code]` + reason). TS `strict` + `noUncheckedIndexedAccess`.
- Config only via `paroles.settings.Settings`; never read `os.environ` elsewhere. Secrets are `SecretStr`, never logged.
- Errors: domain exceptions in `paroles.domain.errors`; adapters translate third-party exceptions.
- Every write to a versioned entity goes through its repository (writes a `revision` in the same transaction).
- Application code connects as `paroles_app` (`create_engine(settings)`). `privileged=True` (the owner) is reserved to
  migrations, the seed and `paroles admin enable-app-role`. Integration tests run as `paroles_app` too.
- Speaker attribution may match a speaker label ONLY against `Person.attribution_names()` (the `display_name`, from
  `persons.yaml` or a Wikidata label a moderator confirmed (S25, ADR-0036), and the curated `match_aliases` from
  `persons.yaml`) and official IDs (`an_actor_ref`, `senat_ref`). `search_aliases` are
  Wikidata's unfiltered aliases (nicknames, misspellings): search only, never attribution, never shown as a name.
- A date known to the year or the month is stored with its precision. Never output `start_date` / `end_date` directly:
  use `start_display()` / `end_display()` (`domain/dates.py`), which return `2016`, `2016-04` or `2016-04-01`.
- New ML engine = new adapter + contract test + eval run + ADR. Prompts live in `adapters/ml/prompts/*.md`, versioned.
- Personal data of whoever sends a report or a reply request (name, e-mail, explanation, reply text before publication)
  is never logged, never echoed in an error, never written to `audit_event.details`; only the `moderation show` and
  `moderation reply show` commands print it, and the site's reading of a report (`POST /v1/moderation/reports/{id}/reading`,
  the name, never the address; S25c), and each records that it did. The text of an appeal and the comment of a
  feedback are never logged, never in an error, never in `audit_event.details` either. A moderation decision always carries its facts
  and its ground, and changes a statement's visibility through the repository (a revision with a fixed public reason).
- Accounts (ADR-0032): the address, a token (link or session) and the handle are never logged, never in an error,
  never in `audit_event.details`; tokens are stored as SHA-256 only. Only the session routes (the account's, from
  S20 its contributions', from S25 the moderation's `/v1/moderation/…`) read the session cookie (`api/deps.py::get_session_token`), and every session route that
  changes something checks the `Origin` (`require_trusted_origin`). In the frontend the session calls are
  `credentials: "include"`; every other call is `"same-origin"` (`"omit"` would strip the staging's Basic auth). A link or sign-in request answers the same whether
  the address has an account or not, also over its per-address limit (only the per-client limit answers 429).
- Moderation of contributions (S25, ADR-0036): a moderator decides a held contribution on its kept copy, never on
  the page as it is today, and a proposed person on its Wikidata item read at decision time (a human, P31 = Q5, named
  by one of its labels; written to `person` in the `community` layer, without attribution aliases or checked X
  accounts); an approval publishes the page's own characters when the words were found there, else the
  contributor's with the attestations the checks ask for, at `human_verified`, through the `EntryWriter`. Every
  decision writes its `moderation_action` and audit event in the transaction that changes the status; the mail to
  the contributor leaves after the commit (`notified_at`, `moderation notify-pending`). Admin accounts never contribute.
  S25c: a decision taken by a person is appealed once, within six months (`APPEAL_WINDOW_MONTHS`), never a legal
  removal nor an automatic refusal; the answer is final. A decision on a statement goes through `ModerateStatement`,
  from the site or the command line; a hide or a legal removal closes every open report on it, and each notifier with
  an address is told (`decision_sent_at`). A feedback is reviewed once (kept or dismissed; dismissed erases its
  comment); a kept one may give the eval set its passage and a corrected label, never the reader's words.
- Contributions (ADR-0033): a proposal is stored as a `paroles.statement/1` entry (`domain/contribution_entry.py`) in
  status `submitted`; only the worker's checks (S21, ADR-0034) write a statement from it, through the `EntryWriter`, and
  only what they publish. Every change to an account's contributions
  holds the account row first (`users.hold`, then re-check `deleted_at`), then locks what it changes; the deletion
  locks the account, then its waiting contributions. A contribution's payload never changes (`set_status` only).
- Entries an import held (S35b, ADR-0041): decided one by one by `ReviewImports`; an approval writes through the
  `EntryWriter` at `human_verified` (a change of a source alone leaves its statements as they are), only what the
  moderator read (`seen`), and a hidden statement stays hidden. The same entry waits once (`HeldEntries`); a refused one
  is never published by an import, even once its publisher is official. The import holds its bot's account per batch.
- Batches of entries (S37, ADR-0037, amends ADR-0033 point 3 and ADR-0036 point 3): an `importer` (a person's
  account) uploads the bytes of a `paroles.statement/1` file; one error refuses it whole, with a report of closed
  `EntryErrorCode`s that tells nothing about what is not public; the file is never stored nor logged. A batch is an
  `import_batch` contribution whose payload is a `paroles.import_batch/1` document; its sample lives in
  `batch_sample` (drawn by the worker), never shown to its importer nor exported. A batch is decided on its sample's
  checks, without a kept copy. Only its acceptance writes statements, in one transaction holding `decisions-gate`
  exclusively (S21 decisions and S25 approvals take it shared, first): one child `add_statement` contribution
  (`batch_id`) per published line, at `sample_checked`, never a line its sample did not find, nor words any check
  already found contradicted (`contradicted_words`), nor a line whose source the base holds at another address or
  licence. A line gives no `source.title` nor `source.published_at`. A statement of a withdrawn batch is never
  restored alone (`BatchWithdrawnError`). Children are left out of the importer's lists; children and batches are
  left out of the daily limit of proposals and the tier (a batch has its own upload limit). Lock order: importer
  account → batch → open appeal → gate → statements → reports.
- Nothing sent to an outside service holds text or personal data (ADR-0028): an error report holds the error and the
  request id, never the request; an LLM trace holds model, prompt version, tokens, duration and cost, never the
  hypothesis, a passage or the answer. Security headers are set by the applications (`api/security.py`,
  `frontend/src/lib/security-headers.ts`); the proxy only adds HSTS and the body cap.
- A public history never sends a stored snapshot (`revision.data`): only the difference of the fields a reader sees,
  and nothing about a version that was not public (`domain/revisions.py`, ADR-0024).
- Frontend: every UI string lives in `src/i18n/fr.ts` (eslint `react/jsx-no-literals` refuses text in a component);
  the API is called only through `src/lib/paroles.ts`, typed by the generated schema.
- Look (S36, ADR-0042): colours only through the tokens of `globals.css` (a test checks the contrast of each pair, light and
  dark), shared class lists in `components/styles.ts`, the serif for titles and quotes, no `style=` attribute (CSP: draw a
  measure as SVG). The search form is the home page (`/recherche` redirects to it); `/personnes` lists who is covered.
  On a passage card, the date, source, moment, verification, contributor and flags stay visible without a click; only the
  actions and details go under "Plus".
- Conventional Commits (`feat(search): …`). Small, atomic commits.
- **Main only** (since 2026-12-04): one developer, so no feature branches and no PRs. Commit on `main`; push when asked.

## Working rules

1. **Plan first** for any non-trivial task: list files, the tests to write (name + behaviour), risks; wait for approval when asked.
2. **Test-driven development** (ADR-0010, `docs/04-quality.md` §4.4). For each behaviour: write the test first, run it and show
   that it fails for the expected reason (red); write the minimal code that makes it pass (green); refactor with the tests green.
   A bug fix starts with a test that reproduces it. Never write production code that no failing test asked for.
   Red and green happen in the same turn (the Stop hook refuses to end a turn with failing tests); every commit is green and
   holds the test with its code. A task is finished only when `make lint` and `make test` pass (and `make test-int` if DB code changed).
3. **No new dependency without justification** (in the plan and commit message; ADR if structural). Prefer stdlib or existing deps.
4. **Update docs**: relevant `docs/*.md`, an ADR (`/adr`) for decisions, tick the step in `docs/05-roadmap.md`.
5. **Never put secrets in code, tests, fixtures or logs.** Use `.env` (gitignored) and `.env.example` with placeholders.
6. Tests never call real external APIs (use fakes or cassettes; real calls only under `@pytest.mark.live`).
7. When uncertain about a library version, API or legal point: say so and check docs; do not guess.

## Do NOT

- Do not modify `evals/datasets/*/test.jsonl` (locked) or tune prompts/thresholds on the test split.
- Do not download media from YouTube on the server, nor store audio/video files (temp only, deleted after transcription).
  Until a transcription is connected (S22, ADR-0039), no recording is read at all: an address of a recording host
  (`domain/recordings.py`) is proposed as audio or video with its moment, a moderator listens at it, and a moment is
  shown only for audio or video (`recording_moment`; an AN record's span is its sitting's video, never shown).
- Do not scrape X (Twitter), nor call its paid API without a new ADR: a tweet enters only by its URL and is read only
  through the oEmbed adapter (`adapters/web/x_oembed.py`, `https://publish.x.com/oembed`: the single robots.txt
  exception, ADR-0034 point 14, legal checklist item 25; never a switch of the page fetcher). It is published without
  review only if its oEmbed author is an account the maintainer checked (`persons.yaml` `x_accounts`) and its words
  are the author's own; a Wikidata-only account, another account, a retweet, words the tweet quotes or an unavailable
  tweet wait for review (ADR-0034 point 14 amends ADR-0030). Fixtures hold fictional tweets only (invented handles,
  words and ids).
- Do not turn the LLM back on (stance by Mistral, summary) before the LLM layer, nor add a paid service, without the
  maintainer's go-ahead (ADR-0030).
- Do not store full press articles publicly; only the person's direct quote + link (+ private snapshot in V2).
- Do not let an import or any other code lift a moderation decision: only a moderator's restore (`moderation restore`,
  or the answer to an appeal on the site, S25c) makes a hidden statement public again, and nothing does for a
  `removed_legal` one.
- Do not bypass the Contribution pipeline to insert statements (bulk imports are bot contributions), nor write statements
  from anything but a validated `paroles.statement/1` entry. An entry never sets `verification_level`, `layer` or `visibility`.
- Do not put invented words of a real person anywhere (fixtures, examples, demos): synthetic text uses fictional persons.
- Do not open bulk import to anyone but the maintainer except through S37's two routes (an adapter by pull request, or an
  entry file uploaded by an `importer` account and accepted as a whole batch by a moderator; ADR-0031), nor deploy a public site before the legal checklist is done and the evaluation (S08b) is published
  (`docs/08-legal-checklist.md`; a password-protected staging only, ADR-0011).
- Do not attribute a statement to a person from an unchecked name (`search_aliases`), nor show a day or a month that
  the source did not state.
- Do not let the LLM write the conclusion or quote anything that is not verbatim in a displayed passage.
- Do not make search result pages SEO-indexable (`noindex`, opaque share links).
- Do not publish a backup, nor any dump but `backup.sh demo-dump` of a database built for the demo (it refuses
  non-public data and the accounts of persons; `docs/ops/demo.md`). The private age key never goes on the server.
- Do not edit `frontend/src/lib/api/` by hand, nor applied Alembic migrations (create a new one).
- Do not introduce microservices, Kubernetes, Redis or a second datastore without an accepted ADR.

## Useful project tooling (.claude/)

- Hooks: auto-format + lint on edited Python/TS files; fast checks on Stop; edits to `.env*` (except `.env.example`),
  locked test sets, the generated client and committed migrations are blocked. They need `jq`; `backend/tests/unit/test_tooling.py`
  keeps them executable (git mode 100755). Settings deny reading and editing secrets files and allow only
  `docker compose up|ps|logs|exec|config`.
- Subagents: `ml-evaluator` (run evals, compare to baseline), `schema-reviewer` (migrations, traceability).
- Skills: `/step S07` (run a roadmap step with the standard TDD protocol), `/adr "title"`, `/eval stance dev`,
  `/retro 1` (read-only review of a phase or a commit range against the roadmap and the phase prompts).
