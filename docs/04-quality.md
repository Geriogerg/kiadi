# 4. Qualité et maintenabilité

## 4.1 Structure du dépôt : un monorepo, et pourquoi

**Choix : un seul dépôt** contenant le backend Python, le frontend et les données de référence.
- Une personne seule : un seul endroit pour les issues, la CI et les ADR.
- Le contrat API (OpenAPI) est généré par le backend et consommé par le frontend **dans le même commit** (`make gen-api`, R05). Un test backend compare `docs/schemas/openapi.json` au code ; la CI régénère `frontend/src/lib/api` et échoue à la moindre différence.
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
├── docker-compose.prod.yml        # surcharges prod : caddy, images GHCR, pas de montage de code (à venir, S17)
├── .env.example                   # TOUTES les variables documentées, aucune valeur secrète (copie locale : .env)
├── .pre-commit-config.yaml
├── .github/workflows/ci.yml       # eval.yml et deploy.yml à venir (deploy.yml : S17)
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
│       ├── fixtures/              # Wikidata (CC0), données synthétiques (séances AN fictives ; personnes fictives dans les entrées du format), courts extraits sous Licence Ouverte ; jamais d'audio ni de texte protégé ; un README par dossier
│       └── cassettes/             # réponses LLM/ASR enregistrées (format maison, `adapters/ml/cassettes.py`) ; à venir, étape R06
├── frontend/
│   ├── package.json, pnpm-lock.yaml, tsconfig.json, next.config.ts
│   ├── src/app/                   # routes App Router
│   ├── src/components/
│   ├── src/lib/api/               # client généré (openapi-typescript) — NE PAS ÉDITER
│   ├── tests/unit/                # Vitest + Testing Library
│   └── tests/e2e/                 # Playwright + axe, contre l'API de test `backend/tests/e2e_server.py` (S12 ; signalement, droit de réponse et pages légales : S15 ; comptes : S19)
├── data/
│   ├── registry/
│   │   ├── persons.yaml           # 29 personnalités, QID
│   │   ├── publishers.yaml        # éditeurs + trust_tier + liste blanche AV
│   │   └── topics.yaml            # 28 thèmes : définitions et exemples inventés (S14, ADR-0025)
│   ├── raw/                       # archives brutes téléchargées (AN) — ignoré par git
│   ├── seed/                      # jeu de départ converti (an-17.jsonl) — ignoré par git
│   ├── annotation/                # tâches et exports de Label Studio (S08) — ignoré par git
│   ├── cache/                     # réponses Wikidata (24 h) — ignoré par git
│   └── demo/                      # petit jeu de démo (3 personnes) pour `make demo` (S17)
├── evals/
│   ├── datasets/
│   │   └── v1/                    # hypotheses, items, origins, qrels, dev, test (verrouillé), LOCK.json, DATASHEET.md (S08)
│   ├── annotation/{GUIDE.md,label_studio.xml}
│   ├── configs/*.yaml             # une config par système évalué
│   └── results/                   # JSON horodatés + LEADERBOARD.md généré
├── notebooks/                     # exploration uniquement (BERTopic…), jamais importés par le code (un test le vérifie ; S14)
└── docs/
    ├── 01-hypotheses.md … 10-licensing.md   # ce dossier de cadrage
    ├── 11-format-entree.md        # contrat du format d'entrée paroles.statement/1 (ADR-0011)
    ├── schemas/statement-1.json   # JSON Schema du format, généré et vérifié par un test
    ├── methodology.md             # publique (FR) : la page `/methodologie` du site la rend à la construction (S13, ADR-0024)
    ├── ops/dev.md                 # environnement de développement (macOS, Linux), jeu de départ
    ├── legal/retention.md         # durées de conservation (à valider par un juriste)
    ├── prompts/phase-0.md         # prompts des sessions de la phase 0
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
- Tous les textes d'interface passent par un module de chaînes FR (`src/i18n/fr.ts`).

## 4.3 Linting et formatage

`backend/pyproject.toml` (extrait indicatif ; **le fichier du dépôt fait foi**, et une dépendance n'y entre qu'avec l'étape qui s'en sert, justifiée dans le plan et le commit) :

```toml
[project]
name = "paroles"
requires-python = ">=3.13,<3.14"
dependencies = [
  "fastapi", "uvicorn[standard]", "pydantic>=2", "pydantic-settings",
  "sqlalchemy[asyncio]>=2", "alembic", "psycopg[binary,pool]>=3", "pgvector",
  "procrastinate", "httpx", "structlog", "typer", "tenacity",
  "trafilatura", "jiwer", "orjson",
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
# L'extra optionnel `ml` (S07, ADR-0013) : jamais analysé, pour que mypy donne le même résultat
# avec ou sans lui (la CI ne l'installe pas).
[[tool.mypy.overrides]]
module = ["torch", "torch.*", "transformers", "transformers.*"]
follow_imports = "skip"
ignore_missing_imports = true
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
include_external_packages = true  # le contrat des adaptateurs de source nomme sqlalchemy et psycopg
[[tool.importlinter.contracts]]
name = "Hexagonal layers"
type = "layers"
layers = ["paroles.api | paroles.cli", "paroles.adapters", "paroles.application", "paroles.ports", "paroles.domain"]
[[tool.importlinter.contracts]]
name = "API never imports ML adapters directly"
type = "forbidden"
source_modules = ["paroles.api"]
forbidden_modules = ["paroles.adapters.ml"]
[[tool.importlinter.contracts]]
name = "Source adapters never write to the database"
type = "forbidden"
source_modules = ["paroles.adapters.sources"]
forbidden_modules = ["paroles.adapters.db", "paroles.application", "sqlalchemy", "psycopg"]
[[tool.importlinter.contracts]]
name = "Core layers take configuration and logging by injection"
type = "forbidden"
source_modules = ["paroles.domain", "paroles.ports", "paroles.application"]
forbidden_modules = ["paroles.settings", "paroles.logging"]
```

> ⚠️ Les versions ne sont pas épinglées dans ce document : `uv add` choisit les dernières, et `uv.lock` les fige. Mise à jour mensuelle avec `uv lock --upgrade` et Renovate.

## 4.4 Tests

### Méthode : développement piloté par les tests (TDD, ADR-0010)

Tout le code est écrit en TDD, y compris par Claude Code (skill `/step`) :

1. **Liste des tests dans le plan.** Avant d'écrire du code, le plan d'une étape liste les tests à écrire (fichier, nom, comportement vérifié, unitaire ou intégration) et relie chaque critère d'acceptation à au moins un test. Le mainteneur valide cette liste : c'est la spécification.
2. **Rouge.** Un test à la fois : on l'écrit, on le lance, et on vérifie qu'il échoue **pour la raison attendue** (l'assertion ou le nom manquant que le test vise, pas une faute de frappe). Un test qui passe tout de suite ne prouve rien.
3. **Vert.** On écrit le code minimal qui le fait passer, puis on relance la suite rapide.
4. **Refactorisation**, avec tous les tests au vert.
5. **Commit vert** : le test et son code partent dans le même commit. On ne commite jamais un test rouge et on ne contourne jamais les hooks. Le rouge et le vert se font dans le même tour de Claude Code : le hook `Stop` refuse de finir un tour avec des tests en échec.

Pas de code de production sans un test en échec qui le demande. Une correction de bug commence par un test qui reproduit le bug. La preuve rouge → vert de chaque test figure dans le résumé de fin d'étape. La couverture reste mesurée en CI (seuil 80 %), mais c'est un filet, pas l'objectif.

### Niveaux de tests

| Niveau | Outil | Ce qui est testé | Quand |
|---|---|---|---|
| Unitaires | pytest + hypothesis | Domaine (machine à états des contributions, normalisation des hypothèses, RRF, segmentation, correspondance approximative), parseurs sur des fixtures réelles | `make test` ; hook Stop à chaque tour de Claude Code (ne tourne pas avant l'étape R01) ; CI. Le pre-commit ne lance pas pytest |
| Contrat | pytest paramétré | Chaque adaptateur d'un port passe la même suite (`tests/contract/test_embedder_contract.py` : un vecteur par texte, dans l'ordre, de la dimension annoncée ; norme 1 ; même vecteur seul ou en lot ; une requête plus proche d'un passage de son sujet). Le faux `HashingEmbedder` (`tests/conftest.py`) la passe en CI ; Qwen3 et BGE-M3 sous le marqueur `ml`. De même `tests/contract/test_stance_contract.py` (S10) : chaque classifieur de position nomme son moteur, son modèle et sa version de prompt, rend une étiquette forte ou nuancée avec une preuve dans le passage, `off_topic` sans preuve ; le faux scripté, la classe majoritaire et Mistral (sur un transport httpx simulé) en CI, la NLI sous `ml` | CI (faux) ; local (vrais modèles) |
| Modèles réels (`ml`) | pytest, extra `ml` | `tests/ml/` : scores des fiches de modèle reproduits, requête vectorisée en moins de 400 ms sur CPU ; `tests/integration/test_search_quality.py` : les 18 hypothèses du corpus synthétique trouvent leur passage dans les 5 premiers | Local, à chaque changement d'embedder ou de recherche : `uv run pytest -m ml` (télécharge les modèles la première fois, environ 3,5 Go dans `~/.cache/huggingface`) |
| Intégration | testcontainers (pgvector/pg18), httpx `AsyncClient` | Migrations aller-retour, dépôts, recherche hybride sur un mini-corpus, API de bout en bout avec un LLM factice ; signalement (ligne, accusé de réception, audit), décision de modération refusée sans motifs, contenu masqué absent de la recherche dans la même transaction, droit de réponse, purge, commandes `paroles moderation` (S15) ; comptes (S19) : même réponse pour toute adresse (même au-delà de sa limite), lien à usage unique (deux ouvertures simultanées n'en font qu'une), limites, courriel parti après la réponse (vu au niveau ASGI), cookie de session (le `__Host-` effacé avec `Secure`), origine exigée sur chaque route de compte qui change quelque chose, réponses et erreurs de compte en `no-store`, export, suppression par anonymisation et ordre des verrous (suppression pendant l'ouverture ou la demande d'un lien, deux suppressions à la fois, rotation de la clé pendant une ouverture ou une suppression, purge pendant une rotation ou une suppression, avec deux inscriptions en attente rangées dans la table à l'envers de leurs identifiants, ou deux sessions qu'une déconnexion a réordonnées), `paroles admin delete-account` et sa ligne de journal, et la recherche de l'adresse et des jetons dans toutes les colonnes de la base, les journaux (niveau DEBUG compris), l'audit et les erreurs | CI |
| Régression ML | `paroles eval` sur `evals/datasets/*/dev` + **cassettes** | Les métriques ne descendent pas sous les seuils de `evals/thresholds.yaml`, qui ne fixe que ceux de `stance` (`macro_f1 ≥ 0.70`, `critical_flip_rate ≤ 0.03`) ; pas encore vérifiés : la cassette et son test attendent une clé Mistral (étape R06) | CI (sous-ensemble *smoke* avec cassettes, déterministe) ; complet en déclenchement manuel ou hebdomadaire |
| Frontend | Vitest + Testing Library | Composants (colonnes « Pour » / « Contre » toujours rendues, carte de passage, conclusion, renvois de la synthèse, liste des personnes, formulaire, page d'une prise de parole, historique des versions, méthode en service), lecture du flux, état de la page de résultat, rendu Markdown et document `docs/methodology.md` réel (un titre, ancres, liens, aucun HTML brut), formulaires de signalement et de droit de réponse (identité exigée selon le motif, refus distingués), réponse publiée sous son propre titre, les quatre documents réels de `docs/legal/pages/` (un titre, aucune durée, personne de nommé, marques remplacées), pied de page (S15), formulaires et pages de compte, lien de connexion envoyé seulement au clic, lu aussi après l'hydratation et de nouveau essayable après une panne passagère, appels de compte en `credentials: "include"` et tous les autres en `"same-origin"`, règles d'adresse et de pseudonyme de l'API reprises par les formulaires, version des CGU lue dans `cgu.md` (S19), types du client généré | `pnpm test` ; CI |
| Bout en bout | Playwright + axe (`@axe-core/playwright`) | Le site construit, dans Chromium, contre une API entière : PostgreSQL en conteneur, toutes les migrations, la séance fictive des fixtures et des modèles factices (`backend/tests/e2e_server.py`, ADR-0023). Parcours de recherche, colonnes de même largeur même vides, renvoi de la synthèse vers son passage, lien de partage (sans flux, `noindex`, titre sans l'hypothèse), contexte et retour, clavier seul ; depuis un passage, la page de la prise de parole avec sa source et sa copie archivée, l'historique avec ses motifs et sa différence, la méthodologie et la méthode en service (S13) ; le profil d'une personne : identité, thèmes, chronologie filtrée par thème et par période, pages suivantes jusqu'aux prises de parole sans date, lien vers la recherche avec la personne choisie, la même page sans JavaScript, réponse du serveur en moins d'une seconde (S14) ; un lecteur signale un passage et reçoit une référence, une demande de droit de réponse est enregistrée sans rien afficher, une réponse publiée apparaît sur la page de la prise de parole, le pied de page mène aux pages légales, les deux formulaires disent sans JavaScript qu'ils en ont besoin (S15) ; inscription par le lien reçu (lu par la route de test `GET /__e2e/outbox`), cookie `HttpOnly` et `SameSite=Lax` envoyé à l'API seule, déconnexion, lien qui ne sert qu'une fois, nouvelle connexion, export sans jeton, suppression, pages de compte qui disent sans JavaScript qu'elles en ont besoin, aucune violation de la politique de contenu pendant le parcours (S19) ; aucune violation WCAG 2.2 A ou AA sur chaque page. Lighthouse reste un contrôle manuel (`docs/ops/dev.md`) | `make e2e` (Docker lancé) ; CI |

**Règle d'or** : les tests unitaires et la CI n'appellent **jamais** une API externe réelle (marqueur `live`). Les LLM et l'ASR sont remplacés par des faux en mémoire ou des cassettes ; aucun test ne joint un serveur de messagerie (faux serveur SMTP et envoi en mémoire, S15).

**Cassettes** (S10, ADR-0017, `adapters/ml/cassettes.py`) : un transport httpx qui rejoue des échanges enregistrés une fois. Un fichier JSONL, une ligne par échange ; la clé de rejeu est l'empreinte de la méthode, du chemin et du corps JSON canonique ; **aucun en-tête n'est stocké** (donc ni clé ni cookie). Une requête absente de la cassette est refusée (« re-record ») : un changement de prompt, de modèle ou de cas se voit tout de suite. Enregistrer demande la clé et `--record`. Pendant l'enregistrement, chaque requête atteint l'API (la cassette ne répond jamais), si bien qu'une nouvelle tentative obtient une nouvelle réponse ; les succès (2xx) sont écrits et la dernière réponse écrite pour une requête est celle qui est rejouée ; une erreur (limite de débit, refus) repart vers l'appelant sans être écrite. Un enregistrement refusé avant toute réponse (pas de clé, clé refusée) n'efface pas la cassette existante ; un refus en cours de route laisse une cassette partielle, à remplacer par la version de git. Procédure : `docs/ops/eval-stance.md` §4.

## 4.5 CI/CD (GitHub Actions) et pre-commit

`.pre-commit-config.yaml` : voir le fichier à la racine du dépôt (il fait foi). Il contient :

- `ruff-check --fix` et `ruff-format` ;
- les vérifications standard (`check-yaml`, `check-toml`, fin de fichier, espaces en fin de ligne, fichiers de plus de 1 Mo, clés privées) ;
- `gitleaks` (détection de secrets) ;
- des hooks locaux, lancés seulement quand les fichiers concernés changent : `mypy --strict`, `import-linter`, `eslint`, `tsc`.

Les hooks locaux appellent `uv run --directory backend …` directement ; pnpm part de `frontend/` (`sh -c 'cd frontend && pnpm …'`), comme `make lint` : depuis la racine, corepack lancerait son pnpm par défaut, qui refuse la version épinglée dans `package.json`. Installation : `cd backend && uv run pre-commit install`. Mise à jour des versions : `uv run pre-commit autoupdate`.

`.github/workflows/ci.yml` : voir le fichier (il fait foi). Quatre tâches, sur chaque `push` d'une branche et chaque *pull request* (et appelé par `deploy.yml`), avec annulation des exécutions devenues obsolètes :

- **backend** : `uv sync --locked`, ruff, mypy, import-linter, puis `pytest -m "not ml and not live"` avec couverture (les tests d'intégration démarrent Postgres via testcontainers) ;
- **frontend** : `pnpm install --frozen-lockfile`, client API régénéré depuis `docs/schemas/openapi.json` et comparé à celui du dépôt (R05), eslint, tsc (dont les tests de types du client), prettier, tests, build ;
- **e2e** (S12) : `uv sync --locked`, `pnpm install --frozen-lockfile`, Chromium installé par Playwright, puis `pnpm e2e` (construit le site, démarre l'API de test et le site, lance les tests) ;
- **gitleaks** : recherche de secrets sur tout l'historique.

À ajouter à l'étape correspondante de la feuille de route : la régression ML (`paroles eval smoke --cassettes`).

`.github/workflows/stack.yml` (S17) : sur une branche, quand les images ou les fichiers de déploiement changent, chaque semaine et à la main, `pytest -m stack` construit les images de production et les lance (en-têtes, serveur de production entier restauré d'une sauvegarde fictive, mémoire de l'API). `ci.yml` et `stack.yml` tournent sur les branches, pas sur les tags.

`.github/workflows/deploy.yml` (S17, ADR-0029) : sur un tag `v*`, appelle `ci.yml`, puis lance `pytest -m stack`, retague l'image de l'API testée en `ghcr.io/geriogerg/paroles-api:<tag>` et la pousse, puis se connecte en SSH au serveur (environnement `staging`, empreinte du serveur vérifiée, aucune action SSH tierce). La clé ne peut lancer que `deploy/remote-deploy.sh` : sauvegarde avant une migration, démarrage, vérification de `/healthz` à travers Caddy, retour à la release précédente si rien n'a migré (`docs/ops/deploy.md`).

## 4.6 Gestion des secrets et des dépendances

- **Secrets** : `.env` local (ignoré par git), `.env.example` exhaustif. En production, fichier `.env` sur le serveur en `chmod 600`, rempli à la main depuis `deploy/env.example` ; une copie hors du serveur avec la clé privée des sauvegardes (`docs/ops/restore.md`). SOPS n'est pas retenu (une personne, un serveur : ADR-0029). Secrets GitHub Actions uniquement pour SSH (`DEPLOY_HOST`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`) ; GHCR passe par le jeton du job.
- Les secrets sont lus **uniquement** par `Settings` (`SecretStr`) et jamais journalisés (filtre structlog qui masque `*_KEY`, `*_TOKEN` et `password`).
- `gitleaks` en pre-commit et en CI ; hook Claude Code `PreToolUse` qui bloque l'écriture dans `.env*` (voir `.claude/`).
- **Dépendances** : `uv.lock` et `pnpm-lock.yaml` versionnés ; **Renovate** avec regroupement hebdomadaire (à venir, aucune configuration dans le dépôt) ; `uv audit` (base OSV ; commande expérimentale d'uv, préférée à `pip-audit` pour ne pas ajouter d'outil) et `pnpm audit --prod` en CI et par `make audit` (S16 ; non bloquants pour l'instant, bloquants avant la mise en ligne publique). Les images tournent sans utilisateur root (`test_tooling.py::test_every_image_runs_as_a_user_that_is_not_root`). Toute nouvelle dépendance doit être justifiée dans la PR ou le commit, avec un ADR si elle est structurante.

## 4.7 Versionnement des données et des modèles

| Objet | Mécanisme |
|---|---|
| Archives brutes (AN : `data/raw/`) et jeu de départ converti (`data/seed/an-17.jsonl`) | **Pas versionnés dans git** : on les retélécharge et on les reconvertit (`docs/ops/dev.md`). Chaque prise de parole garde sa provenance (adaptateur, version, identifiant d'origine, date de récupération) dans sa contribution |
| Jeux d'évaluation (petits, ~1 Mo) | **git** (JSONL) + `DATASHEET.md` + étiquette git `evalset-stance-v1.0` (pas encore posée). Le split `test` est **verrouillé** (hook qui bloque toute modification, changement uniquement via une nouvelle version) |
| Registres (`persons.yaml`, `publishers.yaml`, `topics.yaml`) | git, avec revue |
| Modèles tiers (HF) | Révision **épinglée** (hash de commit HF) dans `settings` ; stockée en base avec chaque sortie (`engine_version`) |
| Prompts | Fichiers versionnés `src/paroles/adapters/ml/prompts/*.md` (en production : `stance_v2.md`, `summary_v1.md` ; les anciennes versions restent dans le dépôt) ; `prompt_version` = nom du fichier + hash court |
| Résultats d'évaluation | `evals/results/<date>_<git-sha>_<system>.json` versionnés, avec `LEADERBOARD.md` régénéré |
| Instantanés de démo | Dump `pg_dump` du jeu de démo (`backup.sh demo-dump` : données publiques seulement, depuis une base construite pour la démo) publié en release GitHub avec sa somme SHA-256, pour `make demo` sans GPU (`docs/ops/demo.md`) |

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
