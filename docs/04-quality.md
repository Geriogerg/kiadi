# 4. Qualité et maintenabilité

## 4.1 Structure du dépôt : un monorepo, et pourquoi

**Choix : un seul dépôt** contenant le backend Python, le frontend et les données de référence.
- Une personne seule : un seul endroit pour les issues, la CI et les ADR.
- Le contrat API (OpenAPI) est généré par le backend et consommé par le frontend **dans le même commit**. La CI échoue si le client TypeScript n'est pas régénéré.
- Claude Code voit tout le contexte (modèle de données, API, front) dans une seule session.
- Pas d'espace de travail uv multi-paquets : **un seul paquet Python**, dont les frontières internes sont imposées par `import-linter`. Plus simple qu'un espace de travail, et tout aussi strict.

```
paroles/
├── CLAUDE.md
├── README.md                      # Présentation (FR) + démarrage rapide
├── LICENSE                        # AGPL-3.0 (code)
├── DATA_LICENSE.md                # ODbL 1.0 (base) + DbCL (contenus) + exceptions
├── Makefile                       # make help / db / api / web / up-full / test / test-int / lint / …
├── docker-compose.yml             # db par défaut ; api, worker, web sous le profil « full » (make up-full)
├── docker-compose.prod.yml        # surcharges prod : caddy, images GHCR, pas de montage de code
├── .env.example                   # TOUTES les variables documentées, aucune valeur secrète (copie locale : .env)
├── .pre-commit-config.yaml
├── .github/workflows/{ci.yml,eval.yml,deploy.yml}
├── .claude/                       # settings.json, hooks/, agents/, skills/
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── Dockerfile                 # image unique api + worker (uv, utilisateur non root)
│   ├── alembic.ini
│   ├── migrations/                # Alembic
│   ├── src/paroles/               # cf. architecture.md §3.2
│   └── tests/
│       ├── unit/                  # domaine, application (faux ports), parseurs
│       ├── integration/           # Postgres réel (testcontainers), API (httpx), dépôts
│       ├── contract/              # tests de contrat des ports (chaque adaptateur passe la même suite)
│       ├── fixtures/              # extraits réels anonymisés : JSON vie-publique, XML AN, segments ASR
│       └── cassettes/             # réponses LLM/ASR enregistrées (vcrpy / pytest-recording)
├── frontend/
│   ├── package.json, pnpm-lock.yaml, tsconfig.json, next.config.ts
│   ├── src/app/                   # routes App Router
│   ├── src/components/
│   ├── src/lib/api/               # client généré (openapi-typescript) — NE PAS ÉDITER
│   └── tests/{unit,e2e}/
├── data/
│   ├── registry/
│   │   ├── persons.yaml           # 30 personnalités, QID, grille d'équilibre
│   │   ├── publishers.yaml        # éditeurs + trust_tier + liste blanche AV
│   │   └── topics.yaml            # taxonomie contrôlée versionnée
│   └── demo/                      # petit jeu de démo (3 personnes) pour `make demo`
├── evals/
│   ├── datasets/
│   │   ├── stance_v1/{dev.jsonl,test.jsonl,DATASHEET.md}
│   │   └── retrieval_v1/{queries.jsonl,qrels.jsonl}
│   ├── annotation/GUIDE.md
│   ├── configs/*.yaml             # une config par système évalué
│   └── results/                   # JSON horodatés + LEADERBOARD.md généré
├── notebooks/                     # exploration uniquement (BERTopic…), jamais importés par le code
└── docs/
    ├── 01-hypotheses.md … 10-licensing.md   # ce dossier de cadrage
    ├── methodology.md             # publique (FR), servie par le site
    ├── ops/windows.md             # pièges du poste Windows (ports, 127.0.0.1, boucle asyncio)
    └── adr/0000-template.md …
```

## 4.2 Conventions de code et typage strict

**Python**
- Python 3.13, `from __future__ import annotations` inutile (3.13) ; **mypy `--strict`** avec le plugin Pydantic ; zéro `Any` implicite ; `# type: ignore[code]` toujours avec un code et une justification.
- Domaine : `@dataclass(frozen=True, slots=True)` ou modèles Pydantic `frozen=True` ; identifiants typés (`PersonId = NewType("PersonId", UUID)`).
- Ports : `typing.Protocol`, avec `@runtime_checkable` seulement si nécessaire.
- Erreurs : une hiérarchie `paroles.domain.errors.DomainError` ; aucune exception d'adaptateur ne remonte non traduite jusqu'à l'API.
- Asynchrone de bout en bout dans l'API ; CPU lourd (reranker, embeddings) via `anyio.to_thread.run_sync` avec un pool limité.
- Docstrings au format Google sur l'API publique des modules ; commentaires en anglais.
- Nommage : `snake_case`, modules courts, pas de `utils.py` fourre-tout.
- Configuration : uniquement via `paroles.settings.Settings` (pydantic-settings) ; **aucune** lecture d'`os.environ` ailleurs.

**TypeScript**
- `strict: true`, `noUncheckedIndexedAccess: true`, `exactOptionalPropertyTypes: true`.
- Les types d'API viennent **uniquement** du client généré.
- Composants serveur par défaut ; `"use client"` seulement si nécessaire.
- Tous les textes d'interface passent par un module de chaînes FR (`src/i18n/fr.ts`), relu par le sous-agent `neutrality-reviewer`.

## 4.3 Linting et formatage

`backend/pyproject.toml` (extrait) :

```toml
[project]
name = "paroles"
requires-python = ">=3.13,<3.14"
dependencies = [
  "fastapi", "uvicorn[standard]", "pydantic>=2", "pydantic-settings",
  "sqlalchemy[asyncio]>=2", "alembic", "psycopg[binary,pool]>=3", "pgvector",
  "procrastinate", "httpx", "structlog", "typer", "tenacity",
  "trafilatura", "rapidfuzz", "jiwer", "orjson",
]

[project.optional-dependencies]
ml = ["torch", "sentence-transformers", "transformers"]   # installé dans l'image worker et en local
mistral = ["mistralai"]

[project.scripts]
paroles = "paroles.cli.main:app"

[dependency-groups]
dev = [
  "pytest", "pytest-asyncio", "pytest-cov", "pytest-recording", "hypothesis",
  "testcontainers[postgres]", "httpx", "mypy", "import-linter", "ruff", "pre-commit",
  "types-pyyaml",
]

[tool.ruff]
line-length = 100
target-version = "py313"
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E","W","F","I","B","UP","N","S","C4","SIM","RUF","PL","PT","ASYNC","DTZ","T20","ERA","TRY","ANN","FBT"]
ignore = ["PLR0913", "TRY003", "ANN401"]
[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "S105", "S106", "ANN", "PLR2004"]
"migrations/**" = ["ANN", "ERA"]

[tool.ruff.format]
quote-style = "double"
docstring-code-format = true

[tool.mypy]
strict = true
python_version = "3.13"
plugins = ["pydantic.mypy"]
warn_unreachable = true
# Ajoutés avec les dépendances correspondantes (pas avant) :
# [[tool.mypy.overrides]]
# module = ["procrastinate.*", "trafilatura.*", "jiwer.*", "pgvector.*"]
# ignore_missing_imports = true

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"   # sinon avertissement, transformé en erreur
addopts = "-ra --strict-markers --strict-config --import-mode=importlib"
markers = [
  "slow: tests > 2 s",
  "integration: nécessite Docker (Postgres)",
  "ml: charge un vrai modèle",
  "live: appelle une API externe réelle (jamais en CI par défaut)",
]
filterwarnings = ["error"]

[tool.coverage.report]
fail_under = 80
exclude_also = ["if TYPE_CHECKING:", "raise NotImplementedError"]

[tool.importlinter]
root_package = "paroles"
[[tool.importlinter.contracts]]
name = "Hexagonal layers"
type = "layers"
layers = ["paroles.api | paroles.worker | paroles.cli", "paroles.pipelines | paroles.adapters", "paroles.application", "paroles.ports", "paroles.domain"]
[[tool.importlinter.contracts]]
name = "API never imports ML adapters directly"
type = "forbidden"
source_modules = ["paroles.api"]
forbidden_modules = ["paroles.adapters.ml"]
[[tool.importlinter.contracts]]
name = "Core layers take configuration and logging by injection"
type = "forbidden"
source_modules = ["paroles.domain", "paroles.ports", "paroles.application"]
forbidden_modules = ["paroles.settings", "paroles.logging"]
```

> Sous Windows, les tests asynchrones tournent sur une `SelectorEventLoop` (hook `pytest_asyncio_loop_factories` dans `tests/conftest.py`) : psycopg en mode asynchrone ne fonctionne pas avec la boucle par défaut de Windows.

> ⚠️ Les versions ne sont pas épinglées dans ce document : `uv add` choisit les dernières, et `uv.lock` les fige. Mise à jour mensuelle avec `uv lock --upgrade` et Renovate.

## 4.4 Tests

| Niveau | Outil | Ce qui est testé | Quand |
|---|---|---|---|
| Unitaires | pytest + hypothesis | Domaine (machine à états des contributions, normalisation des hypothèses, RRF, segmentation, correspondance approximative), parseurs sur des fixtures réelles | Chaque commit (Stop hook + pre-commit `pytest -m "not slow and not integration"`) |
| Contrat | pytest paramétré | Chaque adaptateur d'un port passe la même suite (`tests/contract/test_embedder_contract.py` : dimension, normalisation, déterminisme) | CI |
| Intégration | testcontainers (pgvector/pg18), httpx `AsyncClient` | Migrations aller-retour, dépôts, recherche hybride sur un mini-corpus, API de bout en bout avec un LLM factice | CI |
| Régression ML | `paroles eval` sur `evals/datasets/*/dev` + **cassettes** | Les métriques ne descendent pas sous les seuils de `evals/thresholds.yaml` (ex. `stance.macro_f1 ≥ 0.70`, `retrieval.recall@20 ≥ 0.85`, `critical_flip_rate ≤ 0.03`) | CI (sous-ensemble *smoke* avec cassettes, déterministe) ; complet en déclenchement manuel ou hebdomadaire |
| Frontend | Vitest + Testing Library ; Playwright | Composants (affichage côte à côte, absence de verdict) ; parcours E2E recherche → prise de parole → source | CI |
| Neutralité | test statique | Liste de formulations interdites dans les chaînes FR (« soutient », « est favorable à », « pense que » suivis d'un nom…) | CI |

**Règle d'or** : les tests unitaires et la CI n'appellent **jamais** une API externe réelle (marqueur `live`). Les LLM et l'ASR sont remplacés par des faux en mémoire ou des cassettes.

## 4.5 CI/CD (GitHub Actions) et pre-commit

`.pre-commit-config.yaml` :

```yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.16.1            # ⚠️ mettre la dernière ; `pre-commit autoupdate`
    hooks:
      - id: ruff-check
        args: [--fix]
      - id: ruff-format
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v5.0.0
    hooks:
      - id: check-yaml
      - id: check-toml
      - id: end-of-file-fixer
      - id: trailing-whitespace
      - id: check-added-large-files
        args: [--maxkb=1024]
      - id: detect-private-key
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.24.0            # ⚠️ vérifier
    hooks:
      - id: gitleaks
  - repo: local
    hooks:
      - id: mypy
        name: mypy (strict)
        entry: bash -c 'cd backend && uv run mypy src'
        language: system
        pass_filenames: false
        files: ^backend/src/.*\.py$
      - id: lint-imports
        name: import-linter
        entry: bash -c 'cd backend && uv run lint-imports'
        language: system
        pass_filenames: false
        files: ^backend/src/.*\.py$
      - id: frontend-lint
        name: eslint + tsc
        entry: bash -c 'cd frontend && pnpm lint && pnpm typecheck'
        language: system
        pass_filenames: false
        files: ^frontend/.*\.(ts|tsx)$
```

`.github/workflows/ci.yml` (squelette) :

```yaml
name: ci
on: [push, pull_request]
concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }
jobs:
  backend:
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: backend } }
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6        # ⚠️ dernière version majeure
        with: { enable-cache: true }
      - run: uv sync --locked --all-groups
      - run: uv run ruff check . && uv run ruff format --check .
      - run: uv run mypy src
      - run: uv run lint-imports
      - run: uv run pytest -m "not live and not ml" --cov=paroles --cov-report=xml
      - run: uv run paroles eval smoke --cassettes   # régression ML déterministe
      - run: uv run python -m paroles.api.export_openapi > ../frontend/openapi.json
      - run: git diff --exit-code ../frontend/openapi.json   # le contrat a-t-il été régénéré ?
  frontend:
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: frontend } }
    steps:
      - uses: actions/checkout@v4
      - uses: pnpm/action-setup@v4
      - uses: actions/setup-node@v4
        with: { node-version: 22, cache: pnpm, cache-dependency-path: frontend/pnpm-lock.yaml }
      - run: pnpm install --frozen-lockfile
      - run: pnpm gen:api && git diff --exit-code src/lib/api
      - run: pnpm lint && pnpm typecheck && pnpm test
  e2e:
    needs: [backend, frontend]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker compose -f docker-compose.yml -f docker-compose.ci.yml up -d --wait
      - run: cd frontend && pnpm install --frozen-lockfile && pnpm exec playwright install --with-deps && pnpm e2e
```

`deploy.yml` : déclenché sur un tag `v*` → construit les images `api`, `worker` et `web` (multi-étapes, utilisateur non root), les pousse sur GHCR, puis se connecte en SSH au VPS : `docker compose pull && docker compose run --rm migrate && docker compose up -d`, et vérifie que `/healthz` répond.

## 4.6 Gestion des secrets et des dépendances

- **Secrets** : `.env` local (ignoré par git), `.env.example` exhaustif. En production, fichier `.env` sur le VPS en `chmod 600`, déposé par Ansible ou à la main, **ou** chiffré dans le dépôt avec **SOPS + age** (recommandé : il est versionné et auditable). Secrets GitHub Actions uniquement pour SSH et GHCR.
- Les secrets sont lus **uniquement** par `Settings` (`SecretStr`) et jamais journalisés (filtre structlog qui masque `*_KEY`, `*_TOKEN` et `password`).
- `gitleaks` en pre-commit et en CI ; hook Claude Code `PreToolUse` qui bloque l'écriture dans `.env*` (voir `.claude/`).
- **Dépendances** : `uv.lock` et `pnpm-lock.yaml` versionnés ; **Renovate** avec regroupement hebdomadaire ; `pip-audit` et `pnpm audit` en CI (non bloquants au début, bloquants avant la mise en ligne publique). Toute nouvelle dépendance doit être justifiée dans la PR ou le commit, avec un ADR si elle est structurante.

## 4.7 Versionnement des données et des modèles

| Objet | Mécanisme |
|---|---|
| Corpus bruts (vie-publique, AN) | **Pas versionnés dans git** : on les retélécharge. `raw_document` stocke l'URL, le hash, la date et la version du code (`ingestion_run`) |
| Jeux d'évaluation (petits, ~1 Mo) | **git** (JSONL) + `DATASHEET.md` + étiquette git `evalset-stance-v1.0`. Le split `test` est **verrouillé** (hook qui bloque toute modification, changement uniquement via une nouvelle version) |
| Registres (`persons.yaml`, `publishers.yaml`, `topics.yaml`) | git, avec revue |
| Modèles tiers (HF) | Révision **épinglée** (hash de commit HF) dans `settings` ; stockée en base avec chaque sortie (`engine_version`) |
| Prompts | Fichiers versionnés `src/paroles/adapters/ml/prompts/stance_v3.md` ; `prompt_version` = nom du fichier + hash court |
| Résultats d'évaluation | `evals/results/<date>_<git-sha>_<system>.json` versionnés, avec `LEADERBOARD.md` régénéré |
| Instantanés de démo | Dump `pg_dump` du jeu de démo publié en release GitHub (pour `make demo` sans GPU) |

DVC ou MLflow ne sont pas nécessaires au MVP. À réévaluer dans un ADR si on entraîne des modèles maison (par exemple un classifieur de position distillé).

## 4.8 ADR (Architecture Decision Records)

- Format MADR allégé dans `docs/adr/NNNN-titre-court.md` ; statut `proposed | accepted | superseded by NNNN`.
- **Quand en écrire un** : choix d'un modèle ou d'un fournisseur, nouvelle dépendance structurante, changement de schéma qui touche un principe (traçabilité, visibilité), seuil de vérification, changement de licence.
- La skill Claude Code `/adr` crée le fichier à partir du gabarit et met à jour l'index.
- ADR initiaux livrés dans `docs/adr/` : monolithe modulaire, PostgreSQL unique, ASR Voxtral, embedder, LLM de position, Procrastinate, Next.js, licences.

## 4.9 Documentation

| Document | Public | Langue |
|---|---|---|
| `README.md` | Visiteurs, recruteurs | FR (+ résumé EN) |
| `CLAUDE.md` | Claude Code | FR/EN |
| `docs/*.md` | Développeur | FR |
| `docs/methodology.md` → page `/methodologie` du site | Grand public, journalistes | FR |
| Documentation de l'API | Réutilisateurs | OpenAPI (Swagger UI sur `/docs`, Redoc) |
| Docstrings | Développeur | EN |
| `CHANGELOG.md` | Tous | FR, généré à partir des commits conventionnels (`git-cliff`) |

Commits : **Conventional Commits** (`feat(search): …`, `fix(ingest-an): …`), petits et atomiques.
