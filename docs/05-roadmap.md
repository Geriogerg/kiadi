# 5. Feuille de route

## 5.0 Mode d'emploi

- **Capacité** : ~15 h/semaine. Les estimations incluent les tests et la relecture, mais pas les imprévus. Compte **+30 % de marge**.
- **Tout se fait sur `main`** (décision du 4 décembre 2026 : un seul développeur, pas de branche ni de PR pour éviter les confusions). Une étape = une suite de petits commits verts sur `main`, poussés quand l'étape est terminée ; la CI tourne à chaque `push`. Les _pull requests_ restent pour les contributions extérieures (V2).
- **Protocole pour chaque étape avec Claude Code** (repris par la skill `/step`) :
  1. Lance Claude Code en **mode plan** (`Shift+Tab` ×2) et colle le prompt de l'étape.
  2. Relis le plan : périmètre, fichiers, et surtout la **liste des tests** (nom et comportement attendu de chacun) : c'est la spécification de l'étape. Corrige-le avant d'accepter.
  3. Laisse Claude implémenter **en TDD** (ADR-0010, `04-quality.md` §4.4) : pour chaque comportement, le test d'abord, lancé et vu en échec pour la bonne raison (rouge), puis le code minimal qui le fait passer (vert), puis la refactorisation ; chaque commit est vert et contient le test avec son code. Les hooks lancent le lint, le typage et les tests.
  4. Vérifie toi-même les **critères d'acceptation** (ils sont formulés pour être vérifiables).
  5. Fais mettre à jour par Claude : `docs/` concerné, ADR si nécessaire, case cochée dans `docs/05-roadmap.md`.
- Les prompts supposent que `CLAUDE.md` et `docs/` sont présents à la racine (Claude les lit). Ils restent volontairement précis sur le **quoi** et les **contraintes**, et laissent Claude proposer le **comment** en mode plan.

### Recentrage du 15 décembre 2026 (ADR-0030)

Décision du mainteneur : **d'abord un produit qui marche, sans LLM, testé en local**, puis l'hébergement, puis le LLM.

- **Recherche sans LLM** : on saisit une phrase et une personne ; le site rend les colonnes « Pour » et « Contre » de
  passages sourcés. Les passages sont trouvés comme avant (plein texte, vecteurs, reranker, tous locaux) ; leur position
  vient d'un **modèle NLI local** (déjà dans le dépôt pour l'évaluation), plus du LLM. Le pourcentage reste calculé par le
  code. Pas de synthèse : elle revient avec la couche LLM.
- **Tout en local** : aucun service payant tant que le produit n'est pas validé sur le Mac. S17b (le serveur) attend.
- **Agrandir la base** : PostgreSQL reste la base (un Postgres hébergé, Supabase ou autre, reste possible plus tard par une
  sauvegarde restaurée) ; la base grandit par les imports : autres législatures, saisie à la main, tweets.
- **X seulement, par adresse collée** : pas de moissonnage (contraire aux conditions de X) ; l'API payante de X reste
  une option pour plus tard (⚠️ environ 0,005 $ par tweet lu, à vérifier, voir ADR-0030).
- **La refonte du site** (S36) est définie depuis le 25 décembre 2026 (ADR-0042).

Nouvel ordre : **S32** recherche sans LLM → **S33** saisie à la main → **S34** comptes X et tweets par adresse →
**S35** autres législatures de l'Assemblée nationale → **refonte** (S36) → **S08b** (annotation, mesure du NLI)
→ **S17b**, checklist juridique, **S18** → **couche LLM** (R06, synthèse, Mistral comparé au NLI ; R08 si la latence manque
sa cible). Les étapes S32 à S36 sont décrites dans la section « Recentrage », après la phase 4.

**Complément du 16 décembre 2026 (ADR-0031) : la communauté d'abord, testée en local.** La V2 passe juste après S32 ; le
mainteneur la teste en jouant un contributeur. Les jeux de données de la communauté entrent par un adaptateur proposé sur
GitHub ou par un fichier déposé dans l'application (S37). Ordre en vigueur : **S32** → **S19** → **S20** → **S21** (avec
les tweets, ex-S34) → **S24** (absorbe S33) → **S25** → **S37** → **S22** → **S35** → **S36** (refonte) → **S08b** →
**S17b**, checklist juridique, **S18** → couche LLM (avec S23) → V3.

### Vue d'ensemble et calendrier indicatif

| Phase | Étapes | Effort | Semaines (15 h/sem.) |
|---|---|---|---|
| 0. Fondations | S00 à S02 | ~18 h | 1 à 2 |
| 1. Format d'entrée et jeu de départ | S03, S04, S06 | ~22 h | 3 à 4 |
| 2. Recherche et ML | S07 à S11 | ~50 h (dont ~15 h d'annotation) | 6 à 9 |
| Revue du backend (décembre 2026) | R01 à R16 | ~37 h fermes (+ ~6 h sous condition : R08, R10) | +3 environ, réparties avant S12, avant S08b et avant la mise en ligne |
| 3. Interface | S12 à S14 | ~28 h | 10 à 11 |
| 4. Mise en ligne du MVP | S15 à S18 | ~20 h | 12 à 13 (+ marge → **démo vers la semaine 16**) |
| Recentrage : sans LLM, en local (ADR-0030) | S32 à S35 (+ S36, refonte) | ~26 h (+ la refonte) | +2 environ, avant S08b |
| Sources (après le MVP, ADR-0011) | S05 (audio), S31 (vie-publique) | ~24 h | selon les priorités ; S31 attend un accès de la DILA |
| V2. Contribution et vérification automatique (avancée après S32, ADR-0031) | S19 à S25, S37 | ~78 h (S25 passée de 8 h à 16 h) | +5 |
| V3. Validation communautaire | S26 à S29 | ~45 h | +3 à 4 |

```mermaid
gantt
    dateFormat  YYYY-MM-DD
    axisFormat  S%W
    section Fondations
    S00-S02 :a1, 2026-12-01, 14d
    section Format et jeu de départ
    S03-S06 :a2, after a1, 14d
    section Recherche & ML
    S07-S11 :a3, after a2, 28d
    section Interface
    S12-S14 :a4, after a3, 14d
    section Mise en ligne
    S15-S18 + marge :a5, after a4, 28d
```

---

## Phase 0 : fondations

### S00 · Amorçage du dépôt et de l'outillage

- **Objectif** : un dépôt vide mais « professionnel », où `make db` + `make api`, `make test` et `make lint` fonctionnent et la CI est verte.
- **Prérequis** : Docker, uv, pnpm, Node 24, un dépôt GitHub créé. `CLAUDE.md` et `docs/` de ce dossier copiés à la racine.
- **Tâches** : arborescence du §4.1 ; `backend/pyproject.toml` (configuration du §4.3) ; `src/paroles/` avec les sous-paquets vides et un `__init__.py` ; `settings.py` ; FastAPI minimal avec `/healthz` ; `docker-compose.yml` (db `pgvector/pgvector:pg18` par défaut ; api, worker factice et web sous le profil « full ») ; Next.js 16 vide en TypeScript strict ; `Makefile` ; pre-commit ; `ci.yml` ; `.env.example` ; `LICENSE` (AGPL-3.0) ; ADR 0001 à 0008 recopiés ; `.claude/` (settings, hooks, agents, skills) recopié et testé.
- **Fichiers** : `Makefile`, `docker-compose.yml`, `backend/pyproject.toml`, `backend/src/paroles/{settings.py,api/app.py}`, `frontend/*`, `.github/workflows/ci.yml`, `.pre-commit-config.yaml`, `.claude/**`.
- **Critères d'acceptation** :
  - `make db` puis `make api` (en natif) : `curl localhost:8000/healthz` renvoie `{"status":"ok","db":"ok"}`, et `503` `{"status":"degraded","db":"error"}` quand la base est arrêtée. `make up-full` démarre db, api et worker dans Docker.
  - `make lint` (ruff, mypy strict, lint-imports, eslint, tsc) passe sans erreur.
  - `make test` (rapide, sans Docker) et `make test-int` (avec au moins 1 test d'intégration qui démarre Postgres via testcontainers) passent.
  - La CI GitHub est verte sur `main`.
  - Modifier un `.py` via Claude Code déclenche le hook de formatage (visible dans le transcript).
- **Tests** : `test_settings_loads_from_env`, `test_healthz_reports_db_status` (intégration).
- **Risques** : versions incompatibles (torch et Python 3.13) → isoler `ml` en extra optionnel ; temps passé sur Docker Desktop.
- **Durée** : 6 h.

**Prompt Claude Code :** remplacé par les sessions 0.1 à 0.4 de `docs/prompts/phase-0.md` (développement natif sous Windows : Postgres dans Docker, API et web en natif).

### S01 · Modèle de domaine, schéma et historique des versions

- **Objectif** : toutes les tables de `03-architecture.md` §3.4 (y compris celles de la V2/V3), des migrations Alembic propres et le mécanisme `revision`.
- **Prérequis** : S00.
- **Tâches** : énumérations et entités du domaine (`domain/`), **y compris `layer`, `language`, `country_codes` et les niveaux de vérification de l'ADR-0009** ; modèles ORM SQLAlchemy (`adapters/db/models.py`) ; migration initiale (extensions `vector`, `unaccent`, `pg_trgm`, configuration FTS `paroles_fr`) ; dépôts génériques avec écriture de `revision` dans la même transaction ; rôle SQL applicatif sans `UPDATE`/`DELETE` sur `revision` et `audit_event` ; machine à états `Contribution` (domaine pur) ; utilisateurs robots par défaut (données d'amorçage).
- **Fichiers** : `domain/{enums.py,entities.py,contribution.py,errors.py}`, `ports/repositories.py`, `adapters/db/{models.py,repositories.py,session.py}`, `migrations/versions/0001_initial.py`.
- **Critères d'acceptation** :
  - `alembic upgrade head` puis `downgrade base` puis `upgrade head` passent sur une base vide (test d'intégration).
  - Modifier un `Statement` via le dépôt crée `revision` n° 2 avec l'auteur et le motif ; une tentative d'`UPDATE revision` avec le rôle applicatif échoue.
  - Toutes les transitions interdites de la machine à états lèvent `InvalidTransition` (test exhaustif généré avec hypothesis).
  - `CHECK (is_direct_quote)` est actif sur `statement`.
- **Tests** : `test_contribution_state_machine.py` (property-based), `test_upgrade_downgrade_upgrade_on_a_fresh_database`, `test_update_writes_revision_2_with_author_and_reason`, `test_app_role_cannot` (paramétré : `UPDATE`/`DELETE` sur `revision` et `audit_event`).
- **Risques** : un schéma trop ambitieux qui ralentit le reste → les tables V2/V3 sont créées mais restent minimales (pas de logique).
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.4 and §3.6.
Goal: implement the full data model and versioning mechanism.
1) domain/: enums (all enum types in §3.4), frozen dataclasses for core entities, typed IDs (NewType over UUID),
   and a pure Contribution state machine matching the mermaid diagram in §3.6 (raise InvalidTransition otherwise).
2) adapters/db/: SQLAlchemy 2 typed ORM models for EVERY table in §3.4 (including V2/V3 tables), uuid v7 PKs,
   timestamptz, halfvec(1024) via pgvector, tsvector column, GIN + HNSW indexes (HNSW can be created later, add a TODO in the migration).
3) Alembic initial migration: CREATE EXTENSION vector, unaccent, pg_trgm; custom FTS config `paroles_fr` (french + unaccent);
   an application role `paroles_app` without UPDATE/DELETE on revision and audit_event.
4) Generic repository base that, for versioned entities (marked 🕓), writes a `revision` row (full JSON snapshot, author_id, reason)
   in the same transaction as the change.
5) Seed bot users: bot:vie-publique, bot:an, bot:podcast.
Tests (write them first for the state machine): property-based transitions with hypothesis, migration roundtrip, revision on update,
app role cannot UPDATE revision. Keep domain/ free of SQLAlchemy imports (import-linter must pass).
Plan first, then implement in small commits. Update docs/03-architecture.md if you had to deviate, and explain why.
```

### S02 · Registre des personnes et import Wikidata

- **Objectif** : 30 personnalités chargées avec leurs QID, alias, affiliations datées et identifiants AN.
- **Prérequis** : S01 ; **toi** : établir `persons.yaml` (liste des personnes) avant la session.
- **Tâches** : schéma Pydantic de `persons.yaml` ; adaptateur Wikidata (SPARQL, avec cache disque) : libellés, alias, partis P102 avec qualificatifs de début et de fin, fonctions P39, identifiant AN (⚠️ vérifier la propriété Wikidata de l'identifiant de député AN) ; commande `paroles registry sync` idempotente.
- **Fichiers** : `data/registry/persons.yaml`, `domain/registry.py` (schémas), `adapters/sources/registry_files.py` (lecture des YAML), `adapters/sources/wikidata.py`, `application/registry.py`, `cli/registry.py`.
- **Fait (session 0.8)** : schémas de `persons.yaml` et `publishers.yaml`, chargement avec erreurs localisées (fichier, entrée, champ), `paroles registry validate`, `test_balance_grid`.
- **Fait (session 0.9)** : port `PersonDirectory`, adaptateur Wikidata (une requête SPARQL par lot, cache disque, nouvelles tentatives), cas d'usage `application/registry.py`, `paroles registry sync [--dry-run] [--refresh]`, affiliations rattachées à la personne et à son historique (migration `0004`), compte `bot:registry`. Identifiant AN : propriété Wikidata **P4123** (vérifiée sur wikidata.org/wiki/Property:P4123).
- **Fait (2 décembre 2026)** : `persons.yaml` compte 30 personnes. Synchronisation réelle : 30 `person`, chacune avec au moins une affiliation datée ; relancée, elle ne change rien.
- **Fait (session 0.10, nettoyage de la phase 0)** : précision des dates d'affiliation (migration `0005`) ; alias séparés en `search_aliases` et `match_aliases` (migration `0006`) ; connexion de l'application, des imports et des tests avec le rôle `paroles_app`, sans repli sur le propriétaire ; fixture Wikidata enregistrée (3 fiches réelles) ; `docs/legal/retention.md` ; suppression de `CADRAGE.md`.
- **Modifié (2 décembre 2026, ADR-0010)** : plus de famille politique dans `persons.yaml` ni de grille d'équilibre (`test_balance_grid`, `PAROLES_REGISTRY_MIN_PERSONS_PER_FAMILY` supprimés) ; les 30 personnes sont gardées, triées par nom.
- **Modifié (4 décembre 2026)** : François Bayrou retiré du registre (Wikidata lui donne deux identifiants Assemblée nationale, donc aucune prise de parole ne pouvait lui être attribuée) ; `persons.yaml` compte 29 personnes.
- **Critères d'acceptation** : `paroles registry sync` crée 30 `person` ; relancé, il crée 0 doublon et une révision seulement en cas de changement ; chaque personne a au moins une affiliation datée.
- **Tests** : parseur SPARQL sur une réponse JSON enregistrée (fixture), idempotence (intégration).
- **Risques** : Wikidata incomplet sur les dates de parti → complément manuel dans le YAML (champ `overrides`).
- **Durée** : 4 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.4.1.
Goal: a person registry synced from data/registry/persons.yaml + Wikidata.
- Define a Pydantic schema for persons.yaml (qid, display_name, in_mvp_scope, overrides{aliases, affiliations}). Validate the file at load time.
- Wikidata adapter (port: PersonDirectory): one SPARQL query per batch of QIDs returning labels (fr), aliases (fr),
  P102 party memberships with P580/P582 qualifiers, P39 positions with dates, and the French National Assembly deputy ID
  (find and document the right property; do not guess — if unsure, leave a TODO and make the field optional).
  Cache raw responses on disk (data/cache/wikidata/, gitignored) and use tenacity with backoff; set a descriptive User-Agent.
- CLI: `paroles registry sync [--dry-run]`, idempotent, writes revisions only on actual changes.
Use a recorded SPARQL JSON fixture in tests; no live network in tests (mark any live test with @pytest.mark.live).
```

---

## Phase 1 : format d'entrée et jeu de départ

ADR-0011 : un seul format d'entrée pour toutes les données et un jeu de départ réel (Assemblée nationale, 17ᵉ législature) ; les autres sources (vie-publique, audio) sont reportées après le MVP, section « Sources ».

### S03 · Format d'entrée v1 et import

- **Objectif** : un seul chemin d'entrée pour toutes les prises de parole : le format `paroles.statement/1` (`docs/11-format-entree.md`, ADR-0011), validé en entier, importé par le pipeline de contribution, exportable à l'identique.
- **Prérequis** : S02 ; ADR-0011 accepté.
- **Tâches** : modèles Pydantic du format (champs inconnus refusés, dates partielles avec leur précision, règles Unicode de §11.6) et JSON Schema généré, versionné dans le dépôt ; migration : précision de `statement.spoken_at` et de `source.published_at`, clé d'idempotence d'une prise de parole (identifiant d'origine ou empreinte du texte) ; lecture en flux avec les limites de §11.2 ; cas d'usage d'import (validation complète, puis écriture par lots, une `Contribution` `add_statement` par ligne au nom d'un compte robot, niveau de confiance tiré du registre des éditeurs) ; `paroles import <fichier> --as <robot> [--dry-run]` avec un rapport (lignes, créées, inchangées, révisées, erreurs par ligne et par champ) ; `paroles export` au même format.
- **Fichiers** : `domain/entry_format.py`, `adapters/sources/jsonl_reader.py`, `application/import_statements.py`, `application/export_statements.py`, `cli/data.py`, `migrations/versions/0008_*.py`, `docs/schemas/statement-1.json`, `tests/fixtures/entry_format/` (fichiers valides et invalides, personnes fictives).
- **Critères d'acceptation** :
  - Un fichier valide s'importe ; le réimporter ne change rien ; une ligne modifiée crée une révision, jamais un doublon.
  - Une seule ligne invalide et rien n'est écrit ; chaque erreur donne la ligne, le champ et la raison.
  - Un champ de confiance (`verification_level`, `layer`, `visibility`) dans le fichier est refusé.
  - Aller-retour : import dans une base vide puis export redonne les mêmes entrées.
  - Chaque règle de sécurité de §11.6 a son test (fichier hostile : HTML, caractères de direction et de largeur nulle, lignes trop longues, profondeur excessive).
  - Le JSON Schema versionné est identique à celui généré par les modèles.
- **Tests** : unitaires sur le format (valides, invalides, paramétrés) ; fuzzing du validateur avec hypothesis (aucune entrée ne le fait planter, seules des erreurs de validation) ; intégration : import, réimport, révision, tout-ou-rien, aller-retour.
- **Fait (2 décembre 2026)** : modèles du format et JSON Schema publié (`docs/schemas/statement-1.json`, `paroles data schema`) ; lecture en flux avec limites ; migrations `0008` (précision des dates de `statement` et `source`, `source_record_id`, `text_sha256` calculé par l'application, deux index uniques partiels) et `0009` (index sur la cible des contributions) ; `paroles import` (validation complète, vérification des personnes, contributions de robot, vérifications enregistrées, décision ADR-0009, révision en cas de correction, correction en attente jamais ajoutée deux fois) et `paroles export` (aller-retour identique octet pour octet). L'empreinte du texte est calculée par l'application : PostgreSQL n'a pas de SHA-256 immuable d'un texte.
- **Risques** : un format fixé trop tôt → le tester sur l'échantillon de l'Assemblée (S04) avant de le figer, et sur les métadonnées de vie-publique pour vérifier qu'une source de discours y entrerait.
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/11-format-entree.md (the contract), ADR-0011, ADR-0009 and docs/03-architecture.md §3.4 and §3.6.
Goal: the single ingestion path. Every statement enters as one JSON Lines entry of format paroles.statement/1.
- domain/entry_format.py: Pydantic models (extra="forbid"), partial dates -> (date, DatePrecision), Unicode rules of §11.6,
  closed lists (source kind, licence, attribution method). Generate docs/schemas/statement-1.json; a test compares it.
- Migration 0008: spoken_at_precision on statement, published_at_precision on source (same CHECKs as person_affiliation),
  and an idempotency key per statement (source + source_record_id, else source + sha256 of the normalized text).
- adapters/sources/jsonl_reader.py: streaming reader with the limits of §11.2 (from Settings), errors with line numbers.
- application/import_statements.py: validate the WHOLE file first (all-or-nothing), then write in batches through the
  Contribution pipeline (add_statement, bot contributor given by --as, publisher trust from publishers.yaml only).
  Re-import identical -> no change; changed -> revision; never a duplicate.
- application/export_statements.py + `paroles export`: public statements in the same format (round trip).
- cli: `paroles import FILE --as bot:an [--dry-run]`, `paroles export --out FILE`; report counts and errors.
TDD: list the tests in the plan; hostile-file tests for every rule of §11.6; hypothesis fuzzing of the validator.
Fixtures use fictional persons only (never invented words attributed to a real person).
```

### S04 · Adaptateur de référence : Assemblée nationale (17ᵉ législature) → jeu de départ

- **Objectif** : produire le jeu de départ réel du produit en convertissant les comptes rendus de la 17ᵉ législature au format d'entrée, puis l'importer. C'est aussi le modèle de tout futur adaptateur.
- **Prérequis** : S03.
- **Tâches** : lecture en flux de l'archive Syceron (`syseron.xml.zip`, téléchargement reprenable) avec un parseur XML sans entités externes (`defusedxml`, dépendance à justifier) ; une prise de parole = les paragraphes consécutifs d'un même orateur sur un même point, **sans** interruptions, didascalies ni propos de la présidence de séance (gardés seulement comme contexte) ; orateur `id_acteur` (`PA` + identifiant P4123) → personne du registre par `an_actor_ref`, les autres orateurs étant comptés et ignorés ; `spoken_at` = date de la séance (précision jour) ; `start_ms` = attribut `stime` ; URL du compte rendu ⚠️ (forme à vérifier sur le site) ; `paroles adapt an --zip … --out …` puis `paroles import … --as bot:an`.
- **Fichiers** : `adapters/sources/an_syceron.py`, `cli/adapt.py`, `tests/fixtures/an/` (2 séances **synthétiques** à la structure exacte, orateurs et textes inventés, avec README : une séance réelle aurait obligé les tests à attribuer les mots d'un député à un identifiant fictif).
- **Critères d'acceptation** :
  - Sur les 2 séances de fixture (synthétiques, décision du mainteneur) : nombre attendu de prises de parole par personne ; aucune interruption, didascalie ni propos de présidence dans `text` ; toutes les lignes produites passent la validation du format.
  - La conversion complète de la 17ᵉ législature tourne et donne un rapport (séances, prises de parole par personne, orateurs ignorés).
  - L'import du jeu complet est idempotent (second import : 0 changement).
  - Le jeu produit reste hors du dépôt (`data/seed/`, ignoré par git).
- **Tests** : parseur sur fixtures (unitaire) ; adaptateur → validation du format ; import du résultat des fixtures (intégration).
- **Fait (3 décembre 2026)** : adaptateur `an-syceron` et `paroles adapt an` (règle « une prise de parole », présidence reconnue aussi par son titre, URL du compte rendu vérifiée, ancre `#id_syceron`) ; `defusedxml` ; test `slow` sur l'archive réelle locale. Conversion complète de la 17ᵉ législature : 681 séances, 1 936 prises de parole pour 17 personnes, 101 de moins de 10 mots. Le test sur les données réelles a révélé deux défauts, corrigés avec un test : les séances « uniques » (50) et la présidence sans `roledebat` (environ 55 000 paragraphes). Voir `docs/11-format-entree.md` §11.10. Import du jeu complet dans la base de développement : 1 936 créées (2 min), puis second import : 0 créée, 1 936 inchangées.
- **Risques** : formats différents selon les législatures → un adaptateur par version de format si besoin ; débats parlementaires très différents des entretiens (voir ADR-0011).
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/11-format-entree.md and ADR-0011. The adapter only produces entry-format lines; it never writes to the DB.
Goal: convert the 17th-legislature Syceron archive into paroles.statement/1 entries for registry persons, then import them.
- First show me the structure of one speech (paragraphe: id_acteur, code_grammaire, roledebat, stime, texte) from the fixture
  and the rule you propose for "one statement" (consecutive paragraphs of one speaker on one agenda point). Wait for my OK.
- adapters/sources/an_syceron.py: stream the zip, parse with defusedxml (justify the dependency), skip interruptions,
  stage directions and the chair's procedural speech; map id_acteur to person.an_actor_ref; date = sitting day (precision day);
  start_ms from stime; provenance adapter=an-syceron, source_record_id = id_syceron of the first paragraph.
- cli: `paroles adapt an --zip PATH --out data/seed/an-17.jsonl` with a report; resumable download command optional.
Tests: fixtures of 2 trimmed sittings with expected statements per person; no interruption text in any statement; every line validates.
```

### S06 · Segmentation en passages et contexte

- **Objectif** : découper toutes les `Statement` en `Passage` recherchables, avec un contexte reconstituable.
- **Prérequis** : S04 (jeu de départ importé dans la base) ; les 50 phrases difficiles de `backend/tests/fixtures/sentences/sentences_fr.txt` (prêtes, synthétiques). Pas de file de tâches : la segmentation tourne dans l'import et dans une commande de rattrapage, lancées à la main (Procrastinate arrivera avec la première tâche qui ne peut pas attendre la fin d'une commande).
- **Tâches** : segmenteur de phrases FR (spaCy `fr_core_news_sm` ou pysbd ⚠️ à comparer sur les 50 cas) ; regroupement en passages de 60 à 180 mots, sans couper les phrases ; chaînage précédent/suivant ; dénormalisation de `person_id` et `spoken_at` ; chaque passage reprend le `start_ms` de sa prise de parole (la correspondance caractère → milliseconde au mot près attend les horodatages au mot de l'audio, S05, reporté) ; endpoint `GET /v1/statements/{id}` avec le contexte (prises de parole voisines de la même source).
- **Critères d'acceptation** : couverture de 100 % du texte de chaque `Statement` (propriété : la concaténation des passages redonne le texte) ; aucun passage de plus de 250 mots.
- **Tests** : propriétés (hypothesis) sur des textes générés ; extraits du jeu de départ.
- **Fait (5 décembre 2026)** :
  - **Didascalies d'abord** : sur l'archive réelle, 7 460 didascalies réparties autour de l'italique restaient dans les prises de parole, tous orateurs confondus ; il n'en reste plus aucune que le test `slow` sache reconnaître (versions 2 à 5 de l'adaptateur, `docs/11-format-entree.md` §11.10).
  - **Phrases** : règles maison (ADR-0012), 50/50 sur les cas difficiles contre 35 à 37/50 pour spaCy et pysbd (`scripts/compare_sentence_splitters.py`). La comparaison avec pysbd sur le jeu de départ a révélé trois oublis, corrigés avec un test.
  - **Passages** de 60 à 180 mots, chaînés, versionnés : `passage.segmenter_version`, migrations 0010 et 0011 (droit `DELETE` du rôle `paroles_app` sur `passage`).
  - L'import découpe ce qu'il écrit ; `paroles segment` découpe le reste.
  - `GET /v1/statements/{id}` donne le contexte : 2 passages avant et après, ordonnés par `start_ms`.
  - **Critères vérifiés** :
    - par les propriétés hypothesis (couverture, tranches exactes, 250 mots au plus) et par un test `slow` sur le jeu de départ ;
    - sur la base de développement mise à jour : 1 948 prises de parole et 4 479 passages, toutes couvertes, tranches exactes, chaînage correct, 236 mots au plus (moyenne 146, médiane 162). Les 256 passages de moins de 60 mots sont les 256 prises de parole de moins de 60 mots.
  - **Revue** : l'agent `schema-reviewer` et 5 relecteurs, chaque constat soumis à un vérificateur chargé de le réfuter. Résultat : aucun bloquant ; 9 constats confirmés, tous mineurs, et 3 réfutés. Chaque correction a commencé par un test :
    - phrases : temps quadratique sur une longue suite de ponctuation ; « vol. » et « art. » abréviations seulement devant un nombre ;
    - passages : verrou de la prise de parole et refus de passages coupés dans un texte périmé (course entre `paroles segment` et `paroles import`) ; une même coupe avec d'autres règles garde les identifiants ;
    - adaptateur v4 : réactions sans parenthèse fermante, formules du compte rendu, didascalies plus loin dans une italique (41 sur l'archive entière) ; le test `slow` voit désormais ces formes ;
    - documentation : droits SQL, règles de regroupement.
  - **Seconde revue** des corrections, même méthode : 5 constats confirmés (1 majeur, 4 mineurs) et 4 réfutés. Chaque correction a commencé par un test :
    - passages (majeur) : la course n'était fermée qu'en partie. Une révision qui ajoute du texte ou ne change que l'horodatage passait la vérification par tranche, et `paroles segment` pouvait écrire les passages de l'ancienne version. Il lit désormais chaque prise de parole sous verrou avant de la découper ;
    - phrases : « art. » et « vol. » retiennent aussi le point devant une référence de code ou un chiffre romain (« art. L. 218-2 », « vol. II »), ce que la première correction avait cassé ;
    - adaptateur v5 : formules du compte rendu seulement avec de l'italique (une parenthèse de l'orateur en romain était retirée) ; « L'orateur… », « Madame… » ; réactions sans parenthèse ouvrante. Les 4 dernières didascalies de l'archive sont retirées, aucune autre prise de parole ne change, le jeu de départ non plus ; le test `slow` voit ces formes ;
    - documentation : conditions de « art. » et « vol. » dans l'ADR-0012 et l'architecture.
  - **Restent** :
    - 25 prises de parole sans `start_ms` n'ont pas de contexte ;
    - le contexte ne montre que les orateurs du registre ;
    - supprimer des passages entrera en conflit avec les clés étrangères de `stance_judgment` et `passage_topic`, qui existent déjà (S10, S14) ;
    - vérifier le plan de `statements_to_segment` et du contexte au-delà de 100 000 prises de parole (index `passage (statement_id, segmenter_version)` et `statement (source_id, start_ms, id)` si besoin) ;
    - deux développements de sigles en anglais entièrement en italique entre parenthèses sont retirés comme des didascalies (limite connue, §11.10).
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.3.3.
Goal: deterministic segmentation of Statements into Passages (60–180 words, sentence-aligned, no overlap, prev/next links).
- Compare spaCy fr_core_news_sm sentencizer vs pysbd on backend/tests/fixtures/sentences/sentences_fr.txt (50 synthetic cases,
  format in its README: abbreviations like "M.", "art. 49.3", quotes, ellipses). Pick one, record the comparison in an ADR via /adr.
- Pure function in domain or pipelines (no DB) + pipeline step, run by `paroles import` for new statements and by a
  backfill command for statements already in the DB. No task queue (Procrastinate is not installed yet). Passages keep their statement's start_ms
  (word-level ms mapping waits for the audio pipeline, S05, postponed by ADR-0011).
- GET /v1/statements/{id}: statement, passages, previous/next context (N=2 passages, neighbouring statements of the same source), source, archives.
Property tests: concat(passages) == statement.text (normalized whitespace); max length; offsets monotonic.
```

---

## Phase 2 : recherche et ML

### S07 · Embeddings et recherche hybride

- **Objectif** : `search_passages(person_id, query, k)` hybride (FTS + vecteurs, fusion RRF), mesurable.
- **Prérequis** : S06. Pour l'indexation initiale : un GPU loué (procédure documentée) ou une nuit de CPU.
- **Tâches** : ports `Embedder` et `LexicalIndex`/`VectorIndex` ; adaptateur Qwen3-Embedding-0.6B (instruction de requête, `halfvec`) et adaptateur BGE-M3 ; commande d'indexation par lots reprenable (`paroles index embed --model … --batch 64`) ; script `scripts/gpu_batch.md` (procédure de location de GPU dans l'UE, export et import des vecteurs en Parquet) ; index HNSW ; requête SQL hybride avec RRF (`k=60`) et `hnsw.iterative_scan` ; filtres par date, type de source et thème.
- **Critères d'acceptation** : sur le jeu de démo, une requête prend moins de 300 ms côté base (EXPLAIN ANALYZE joint) ; l'embedding de requête prend moins de 400 ms sur CPU ; réindexer ne mélange jamais deux modèles (contrainte et test).
- **Tests** : contrat `Embedder` ; RRF (unitaire) ; recherche sur un mini-corpus en intégration (les attendus vont dans le top 5) ; un passage `unverifiable` n'est trouvé qu'avec l'option « Inclure les non vérifiées ».
- **Risques** : RAM du VPS → modèle chargé une seule fois par processus et `halfvec`.
- **Fait (7 décembre 2026)** (ADR-0013) :
  - **Un index, un modèle** : table `embedding_index` à une seule ligne, et clé étrangère de `passage.embedding_model` vers elle (migration 0012). Seuls les passages publics de personnes actives reçoivent un vecteur. Le premier modèle est inscrit sous verrou : deux premières vectorisations simultanées laissent un seul modèle. Changer de modèle demande `--replace`, qui efface d'abord tous les vecteurs et s'inscrit dans l'audit.
  - **Modèles** : adaptateurs Qwen3-Embedding-0.6B (dernier jeton, instruction de requête) et BGE-M3 (jeton CLS), aux commits Hugging Face épinglés dans `paroles.settings`. Extra `ml` (torch, transformers), torch CPU sous Linux, hors CI. L'import ne vectorise pas.
  - **Commandes** : `paroles index embed`, qui reprend où elle s'était arrêtée. Chemin GPU par fichiers JSONL (float16 en base64) : `export-texts` → `embed-file` → `import-vectors`. Puis `paroles search Q… "hypothèse"`. Écarts au plan : JSONL plutôt que Parquet (pas de nouvelle dépendance, lecture ligne à ligne, reprise par ajout) ; la procédure est dans `docs/ops/gpu-batch.md`, et non `scripts/gpu_batch.md`.
  - **Recherche** : 100 candidats plein texte et 100 vectoriels, fusionnés par RRF (k = 60) dans l'application. Filtres : dates, types de source, thèmes, « inclure les non vérifiées ». Le parcours HNSW est itératif (`relaxed_order`).
  - **Écart au plan approuvé** : le plein texte ne garde que les passages qui contiennent au moins la moitié des mots de la requête, et non plus un seul. Avec « un seul mot », les négatifs difficiles du mini-corpus (« retraite aux flambeaux ») passaient devant les paraphrases trouvées par les seuls vecteurs. Sur les 6 paraphrases, avec les vrais modèles :
    - avant la correction : rangs 48, 4, 1, 13, 37 et 8 (BGE-M3) ;
    - après : toutes premières avec BGE-M3, et rangs 5, 1, 1, 1, 1 et 1 avec Qwen3.
  - **Critères vérifiés** :
    - **embedding de requête sur CPU** : médiane de 81 ms pour Qwen3 et de 37 ms pour BGE-M3 (`tests/ml/test_embedder_latency.py`, seuil 400 ms) ;
    - **requête dans la base** (`scripts/explain_search.py`, sur la base de développement : 4 479 passages, 3 personnes, 5 hypothèses) : plein texte en 2,4 ms de médiane (7,0 au plus), vecteurs en 3,6 ms (10,6 au plus), recherche complète en 101 ms ;
    - **à l'échelle** (`scripts/search_scale_check.py`, 300 020 passages synthétiques, vecteurs aléatoires) : pour la personne la plus présente (12 416 passages), plein texte en 40 ms et vecteurs en 59 ms au plus, avec HNSW dans les 12 plans et 100 lignes rendues ; une personne de 20 passages les retrouve tous. L'index HNSW fait 781 Mo et se construit en 75 s ;
    - **jamais deux modèles** : la clé étrangère, plus des tests sur la vectorisation, l'import de fichiers, `--replace`, la recherche avec un autre modèle et deux premiers modèles en même temps ;
    - **mini-corpus** de 200 passages synthétiques (`tests/fixtures/search/`) : les 12 hypothèses lexicales trouvent leur cible dans le top 5 avec le faux embedder ; les 18 la trouvent, paraphrases comprises, avec chacun des deux vrais modèles (`test_search_quality.py`, marqueur `ml`) ;
    - un passage `unverifiable` n'est trouvé qu'avec l'option.
  - **Vectorisation du jeu de départ** : 4 479 passages en 13 min 43 s sur le GPU du Mac (MPS, Qwen3).
  - **Revue** `schema-reviewer` : aucun bloquant. Corrigé avec un test : l'inscription du modèle sous verrou ; les personnes inactives sans vecteur ; la lecture des passages par identifiant limitée aux publics. Documenté : le nettoyage hors ligne avec `VACUUM` ; le comportement de `hnsw.max_scan_tuples`.
  - **Restent** :
    - comparer Qwen3 et BGE-M3 sur le jeu d'évaluation (S08) ;
    - mesurer la latence sur le VPS (S17), le débit d'un GPU CUDA et l'écart float16/float32 entre GPU et CPU ;
    - la requête est toujours analysée en français (`paroles_fr`) ;
    - les personnes de 1 000 à 5 000 passages n'ont pas été mesurées à l'échelle ;
    - constats mineurs de la revue : la migration efface les vecteurs sans audit (sans effet tant qu'il n'y en a pas en production) ; `store` traduit toute `IntegrityError` en conflit ; l'index `ix_passage_embedding_model` sert peu.
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.3–2.4, docs/03-architecture.md §3.3.4–3.3.5.
Goal: hybrid retrieval for passages of one person.
- ports: Embedder (embed_documents, embed_query, dim, model_id), LexicalIndex, VectorIndex.
- adapters/ml: qwen3_embedder.py (Qwen3-Embedding-0.6B, query instruction prompt, normalize, pinned HF revision from settings),
  bge_m3_embedder.py. Add the `ml` extra deps only now, and justify in the commit message.
- Resumable batch job `paroles index embed --model X --batch 64 [--export-parquet path] [--import-parquet path]`
  so I can compute vectors on a rented GPU and import them on the VPS. Document the GPU procedure in docs/ops/gpu-batch.md.
- SQL: HNSW on halfvec cosine; FTS on tsv with `paroles_fr`; hybrid query = top100 lexical ∪ top100 vector (iterative_scan=relaxed_order,
  filtered by person_id and is_searchable) fused with RRF(k=60). Keep the SQL in one well-tested module.
  is_searchable leaves unverifiable passages out (migration 0007); an `include_unverifiable` option filters on
  visibility = 'public' instead. Test: an unverifiable passage is found only with the option.
- Guarantee: one index = one embedding_model (DB constraint or partial index + test).
Tests: Embedder contract suite (use a tiny deterministic fake embedder in CI; real models marked @pytest.mark.ml),
RRF unit tests, integration test on a 200-passage fixture corpus.
Show EXPLAIN ANALYZE of the hybrid query on the demo dataset.
```

### S08 · Jeu d'évaluation v1 : outil, protocole et annotation

- **Objectif** : ~300 triplets (hypothèse, passage, position) et des jugements de pertinence pour la recherche, annotés selon `07-evaluation.md`.
- **Prérequis** : S07 (pour constituer le *pool* de candidats). **Toi** : rédiger 70 à 80 hypothèses (voir `07-evaluation.md` §7.1).
- **Tâches** : `paroles eval build-pool` (pour chaque hypothèse, union des top 10 BM25, dense et hybride → candidats dédupliqués) ; export vers l'outil d'annotation (**Label Studio** ⚠️ ou une page d'administration maison) ; schéma JSONL ; import ; calcul de l'accord inter-annotateurs (alpha de Krippendorff) ; split dev/test **verrouillé** ; `DATASHEET.md`.
- **Critères d'acceptation** : au moins 300 triplets de position, 30 % doublement annotés, α ≥ 0,67 (sinon révision du guide et nouvelle passe) ; split test verrouillé (hook) ; datasheet complète.
- **Tests** : validation du schéma JSONL ; calcul de l'α sur des cas connus.
- **Risques** : **temps d'annotation sous-estimé** (compter ~15 h) ; biais de l'annotateur unique → second annotateur sur 30 %.
- **Plan révisé (7 décembre 2026, ADR-0015)** : S08 est coupée en deux.
  - **S08a, outillage** : fait (détail ci-dessous).
  - **S08b, annotation** : reportée juste avant S18, pour construire le produit d'abord. Les hypothèses sont écrites dès maintenant (`evals/datasets/v1/hypotheses.jsonl`), avant que le produit existe, pour qu'elles ne penchent pas vers ce qu'il sait déjà faire ; elles ne changent plus. Restent : importer et vectoriser le jeu de départ complet, construire le *pool*, ~15 h d'annotation, la seconde passe sur 30 %, l'arbitrage, α ≥ 0,67, le split, `DATASHEET.md`. Puis les mesures reportées de S09, S10 et S14.
  - **Condition de mise en ligne publique** : S08b faite et ses mesures publiées (S18).
  - **Recentrage (ADR-0030)** : S08b vient après S32 à S36. Elle mesure d'abord le **NLI**, le classifieur de production ;
    Mistral se mesure avec la couche LLM. Le *pool* se construit sur la base agrandie par S35 (les identifiants des passages
    se figent à l'annotation).
- **S08a : outillage fait (7 décembre 2026)** (ADR-0014, accepté) :
  - **Annotation** :
    - Label Studio 1.23.2 en local (`make annotate`), configuration `evals/annotation/label_studio.xml` ;
    - trois passes, un projet chacune : tout le pool ; puis 30 % d'items doublement annotés, dont tous ceux des hypothèses sensibles ; puis l'arbitrage ;
    - guide complet dans `evals/annotation/GUIDE.md`, procédure dans `docs/ops/annotation.md`.
  - **Commandes** `paroles eval` :
    - `build-pool` : top k du plein texte, des vecteurs et de l'hybride ; incrémental, origines à part ;
    - `export-ls` et `import-ls` : les numéros d'utilisateur deviennent des pseudonymes ;
    - `gold` : étiquettes de référence, `qrels.jsonl`, liste des conflits ;
    - `agreement` : alpha, kappa, matrice de confusion ;
    - `split` : par hypothèse, stratifié, `LOCK.json`.
  - **Fichiers** : JSONL validés ligne à ligne (`paroles.domain.eval_set`), un dossier par version du jeu.
  - **Verrou du split test** : la commande, un test en CI (SHA-256), un hook pre-commit, le hook Claude.
  - **Écart au plan** : deux comportements ajoutés pendant l'implémentation, la sélection de la seconde passe et la fusion des étiquettes (une étiquette par annotateur, la plus récente).
  - **Vérifié** :
    - α de l'exemple de Krippendorff (2011) : 0,743 ; α de l'exemple de Wikipédia : 56/81 ; κ pondéré du tableau Siskel-Ebert : 0,4269 ;
    - de bout en bout contre une instance jetable de Label Studio 1.23.2 : configuration et tâches acceptées, tâche incomplète refusée, export relu, conflit trouvé ;
    - couverture des nouveaux modules entre 91 et 100 %.
  - **Revue indépendante** (4 relecteurs, chaque constat contre-vérifié deux fois), corrigé avec un test :
    - une étiquette de référence périmée après de nouvelles étiquettes pouvait entrer dans le split test verrouillé ;
    - l'alpha comptait les accords « hors sujet » comme des accords sur la position : 0,68 au lieu de −0,14 dans le cas du relecteur ; l'alpha tenu au seuil ne compte plus que les passages pertinents ;
    - des identifiants d'hypothèse en double faisaient juger des passages contre une autre hypothèse ;
    - un split pouvait verrouiller un test vide ;
    - des erreurs d'utilisation finissaient en trace d'appel (export malformé, dossier absent, sortie sous `data/annotation/`) ;
    - deux utilisateurs sous un même pseudonyme effaçaient un désaccord ;
    - le contrôle des gros fichiers (1 Mo) aurait refusé le jeu : 20 Mo pour `evals/datasets/`.
  - **Restent** (critères d'acceptation) :
    - les 70 à 80 hypothèses (`docs/ops/annotation.md` §1) et ~15 h d'annotation ;
    - au moins 300 triplets, 30 % doublement annotés, α ≥ 0,67 ;
    - la fiche `DATASHEET.md` à compléter après l'annotation ;
    - vérifier dans le navigateur que la position n'apparaît que pour un passage pertinent.
  - **Suites** :
    - S09 : étendre le pool avec BGE-M3 et les rerankers ; tirer les qrels de test de `test.jsonl` (le verrou ne couvre pas `qrels.jsonl`) ;
    - un passage recoupé par une nouvelle segmentation serait proposé à nouveau sous un autre identifiant ;
    - l'échantillon de la seconde passe change si on le réexporte après un import partiel.
- **Durée** : 6 h de dev + 15 h d'annotation.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/07-evaluation.md entirely.
Goal: tooling for the v1 evaluation set (I do the annotation myself).
- evals/datasets/schema.py: Pydantic models for hypotheses.jsonl, stance items (hypothesis_id, passage_id, passage_text snapshot,
  context snapshot, label, flags, annotator, timestamp) and retrieval qrels (graded 0/1/2).
- `paroles eval build-pool --hypotheses evals/datasets/hypotheses_v1.jsonl --k 10`: pool = union of top-k from lexical, dense and hybrid
  (dedup), shuffled, system origin hidden from annotators.
- Export/import for Label Studio (provide the labeling config XML implementing the guide's labels + flags) — if you think a minimal
  admin page is simpler, propose it in the plan with pros/cons and let me choose.
- `paroles eval agreement`: Krippendorff's alpha (nominal) + confusion matrix between annotators.
- `paroles eval split --seed 42 --test-ratio 0.6` stratified by label and source kind; write test.jsonl and mark it locked
  (a pre-commit/Claude hook must block edits to evals/datasets/*/test.jsonl).
- DATASHEET.md template filled with what we know.
```

### S09 · Reranker et harnais d'évaluation de la recherche

- **Objectif** : comparer BM25 seul, dense seul, hybride, puis hybride + reranker, avec des métriques publiées.
- **Prérequis** : S08 (qrels).
- **Tâches** : port `Reranker` ; adaptateurs bge-reranker-v2-m3 et Qwen3-Reranker-0.6B ; `paroles eval retrieval --config evals/configs/*.yaml` → Recall@k, P@k, nDCG@10, MRR, latence p50/p95 ; génération de `LEADERBOARD.md` ; ADR-0004 (choix de l'embedder et du reranker) basé sur les chiffres.
- **Critères d'acceptation** : résultats de 6 configurations dans `evals/results/` ; ADR rédigé avec les chiffres ; reranker activé seulement s'il améliore le nDCG@10 d'au moins 2 points **et** reste sous 3 s p95 sur CPU.
- **Plan révisé (7 décembre 2026)** : tout le code se fait maintenant (port, adaptateurs, métriques, harnais, `LEADERBOARD.md`), testé sur des données synthétiques ; le reranker reste désactivé par défaut. Les 6 configurations mesurées, ADR-0004 et la décision sur le reranker attendent les qrels de S08b.
- **Code fait (7 décembre 2026)** (ADR-0016, proposé) :
  - **Métriques** (`domain/ir_metrics.py`, bibliothèque standard seule) : Recall@k, P@k, nDCG@k, MRR, percentile linéaire, bootstrap percentile reproductible.
  - **Conventions** : jugements tirés des étiquettes *gold* du fichier du split (jamais `qrels.jsonl`) ; pertinent à partir du grade 1 ; passage non jugé = non pertinent, avec judged@10 pour voir les trous du *pool* ; moyennes sur les hypothèses qui ont un passage pertinent ; latence de toute la recherche, après une recherche d'échauffement.
  - **Reranker** : port `Reranker`, adaptateurs bge-reranker-v2-m3 (sigmoïde du logit) et Qwen3-Reranker-0.6B (probabilité de « yes », gabarit de la fiche du modèle, instruction versionnée), révisions épinglées, sans nouvelle dépendance. `SearchPassages` réordonne les 50 premiers passages de la fusion ; **désactivé par défaut** (`PAROLES_RERANKER=none`).
  - **Commandes** : `paroles eval retrieval --config … --dataset … [--split dev|test]` (le split test exige un verrou intact) → `evals/results/<date>_<révision>_<jeu>-<split>_<config>.json` et `LEADERBOARD.md` régénéré, avec le verdict du reranker calculé par le code ; `paroles eval leaderboard` ; `build-pool --reranker` (suite de S08a) ; `paroles search --reranker`.
  - **Configurations** : les six de §7.3 dans `evals/configs/`. Procédure et ordre des runs (un index, un modèle) : `docs/ops/eval-retrieval.md`.
  - **Revue indépendante** (5 relecteurs, chaque constat contre-vérifié par 3 sceptiques ; 13 constats retenus sur 22), corrigé avec un test : un run de test écrasait le résultat de dev de la même configuration (nom de fichier sans jeu ni split) ; chaque run après le premier était marqué `-dirty` (il réécrit `LEADERBOARD.md`, suivi par git) ; un run sans hypothèse évaluable faisait planter le classement ; des seuils de pertinence différents partageaient un tableau ; le message d'erreur d'index de `eval retrieval` donnait la mauvaise commande ; deux branchements de la ligne de commande sans test. Documentation corrigée (pool des rerankers avec BGE-M3, chemin GPU).
  - **Première lecture de la latence** : 50 passages synthétiques notés sur le CPU de la machine du mainteneur (float32, lots de 16, machine au repos, `tests/ml/test_reranker_latency.py`) : p95 de 4,43 s pour bge-reranker-v2-m3 et de 12,78 s pour Qwen3-Reranker-0.6B (p50 4,41 s et 12,49 s ; 4,40 s et 12,30 s à une seconde mesure). Aucun des deux ne tient le seuil de 3 s sur le top 50 : en l'état, la règle d'ADR-0004 les refuserait quel que soit leur gain. Décision du 7 décembre 2026 : ne rien changer maintenant (reranker désactivé), le test est marqué comme échec attendu (`xfail`), et des accélérations sont à essayer avant S08b (voir les suites).
  - **Restent pour S08b** : les six mesures sur dev, la révision d'ADR-0004 avec les chiffres et la décision sur le reranker ; la latence sur le CPU du VPS (S17).
  - **Suites, avant S08b** : essayer de tenir les 3 s sans perdre en qualité : reranker le top 20 plutôt que le top 50 (`rerank_depth`, réglable par configuration), la quantification int8 dynamique sur CPU, des lots triés par longueur (moins de remplissage), le nombre de fils de torch. Chaque piste se mesure avec `tests/ml/test_reranker_latency.py`, puis avec le harnais à S08b.
- **Tests** : métriques IR sur des cas calculés à la main ; contrat `Reranker`.
- **Durée** : 6 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/07-evaluation.md §7.2–7.4.
Goal: retrieval evaluation harness + reranker.
- ports/reranker.py + adapters bge_reranker.py and qwen3_reranker.py (CPU-friendly, batch, max_length 512, pinned revisions).
- evals runner: config YAML (retriever: lexical|dense|hybrid, embedder, reranker|none, k values) -> metrics Recall@{5,10,20,50},
  P@{5,10}, nDCG@10, MRR, latency p50/p95, all with bootstrap 95% CIs. Implement metrics yourself (small, tested) — no heavy deps.
- Results to evals/results/<date>_<sha>_<config>.json and regenerate evals/results/LEADERBOARD.md.
- Run the 6 configs listed in docs/07-evaluation.md §7.3 on the dev split only. Then draft ADR-0004 with numbers via /adr.
Tests: metric functions on hand-computed examples; reranker contract.
```

### S10 · Classification de la position (LLM et baselines) et évaluation

- **Objectif** : un `StanceClassifier` de production évalué contre des baselines, avec des sorties traçables.
- **Prérequis** : S08, S09 ; clé Mistral (pour les mesures et la cassette) ; compte Langfuse UE (reporté à S16, ADR-0017).
- **Tâches** : port `StanceClassifier` ; prompt versionné (`prompts/stance_v1.md`) : hypothèse **de l'utilisateur**, passage, contexte, définitions des étiquettes et drapeaux, sortie JSON validée par Pydantic, **span justificatif obligatoirement présent dans le passage** ; adaptateurs Mistral (sortie structurée, température 0, nouvelles tentatives, plafond budgétaire) et NLI (baseline) ; cache `stance_judgment` ; traces Langfuse ; `paroles eval stance` → F1 macro, F1 par classe, matrice de confusion, **taux d'inversion critique** (`supports↔contradicts`) ; itération de prompt **sur le split dev uniquement** ; évaluation finale sur test ; ADR-0005.
- **Critères d'acceptation** : F1 macro sur test publié avec un intervalle de confiance ; inversion critique ≤ 3 % (sinon réglage du seuil et repli `nuanced`) ; coût moyen par recherche mesuré ; la sortie du classement est une étiquette, un span et une confiance (la synthèse est produite à S11).
- **Plan révisé (7 décembre 2026)** : tout le code se fait maintenant (port, prompt `stance_v1`, adaptateurs Mistral et NLI, cache, `eval stance`, cassettes du *smoke eval* sur des exemples synthétiques). Sans split dev, les exemples du prompt sont écrits à la main avec des personnes fictives ; ils seront remplacés par des exemples du split dev après S08b. Le F1 mesuré, le seuil d'inversion critique et ADR-0005 attendent S08b.
- **Code fait (7 décembre 2026)** (ADR-0017, proposé) :
  - **Décisions validées par le mainteneur** : Langfuse passe à S16 (traces par `stance_judgment`, la table `llm_usage` et structlog d'ici là) ; la baseline NLI (mDeBERTa-v3 XNLI, révision épinglée) sert à l'**évaluation seulement**, ses données d'entraînement étant CC BY-NC ; la production épingle **Mistral Small 4** (`mistral-small-2603`, `mistral-small-2506` étant retiré), raisonnement désactivé, température 0, graine fixe, sortie JSON stricte, point d'accès UE.
  - **Contrat** (`domain/stance.py`) : étiquette, drapeaux triés, confiance, preuve demandée mot pour mot et retrouvée dans le passage (variantes d'espaces, d'apostrophes et de points de suspension tolérées), stockée en positions dans le texte original ; codes de rejet fixes, jamais le texte du modèle ; plancher de confiance appliqué à l'affichage seulement. Hypothèse normalisée et hachée (`domain/hypothesis.py`), réutilisable par S11.
  - **Adaptateurs** : Mistral (une nouvelle tentative corrective sur sortie invalide ; 429, 5xx et réseau retentés ; autre 4xx → `ConfigurationError` qui arrête tout ; coût par appel ; un événement structlog sans clé ni texte d'hypothèse) ; NLI ; classe majoritaire ; suite de contrat commune.
  - **Cache, coûts, budget** (`ClassifyStance`) : cache `stance_judgment` par hypothèse normalisée et système exact ; table `llm_usage` (migration `0014`, lecture et insertion seulement pour `paroles_app`) ; plafond mensuel `PAROLES_LLM_MONTHLY_BUDGET_EUR` sur le mois UTC, passages au-delà « non classés » ; `stance_judgment` en `ON DELETE CASCADE` sur le passage (migration `0013`, qui lève le blocage de la resegmentation laissé par S06).
  - **Évaluation** : `paroles eval stance` sur un split ou sur des cas synthétiques, cinq configurations dans `evals/configs/stance/`, F1 macro, inversion critique, précisions fortes, F1 `off_topic`, exactitude, ECE, matrice de confusion, chiffres par classe et par drapeau, coût par recherche, latence après un appel d'échauffement, bootstrap sur les hypothèses ; tableau « Position » dans `LEADERBOARD.md` ; cassettes maison sans en-têtes ; 30 cas synthétiques `tests/fixtures/stance/smoke.jsonl` ; bornes posées dans `evals/thresholds.yaml` avant tout enregistrement. Procédure : `docs/ops/eval-stance.md`.
  - **Revues** : base de données (aucun blocage ; corrigé avec un test : un coût NaN aurait désactivé le budget) ; évaluation (lecture de contrôle des baselines sur les 30 cas : classe majoritaire F1 macro 0,000, NLI 0,500 ; corrigés avec un test : matrice de confusion absente, chiffres par classe non affichés, latence NLI gonflée par le chargement du modèle, deux cas *smoke* marqués `needs_context` contre GUIDE §5, une ironie trop manifeste pour son étiquette `nuanced`) ; revue finale indépendante (4 relecteurs, chaque constat contre-vérifié par un sceptique ; 11 constats retenus sur 15, soit 8 défauts), corrigés avec un test : une preuve trouvée à l'intérieur d'un mot (« acceptable » dans « inacceptable ») ; l'enregistrement d'une cassette gardait les erreurs 429 et 5xx et un refus effaçait la cassette ; un résultat stocké devenait illisible si le défaut d'une option d'un autre classifieur changeait ; l'accent aigu tapé comme apostrophe n'était pas replié ; le jugement d'un passage supprimé entre-temps annulait la ligne de coût de son appel ; un refus après une réponse payée la faisait disparaître du journal ; un test qui vérifiait un dossier où rien ne pouvait être écrit ; la docstring des modèles qui niait toute cascade. Puis une vérification adversariale de ces correctifs (3 relecteurs), corrigée avec un test : un nombre ou un mot composé coupé (« 500 euros » dans « 1 500 euros », « cumul » dans « non-cumul ») ; les écritures sans espaces (chinois, japonais, thaï) refusées par la règle des mots entiers ; l'oxia et le tonos grecs repliés autrement que l'accent aigu ; l'enregistrement qui rejouait encore une réponse 200 inutilisable à ses nouvelles tentatives ; l'écriture d'un coût payé interrompue par le refus d'un autre appel ; un verrou `FOR NO KEY UPDATE` au lieu de `FOR KEY SHARE` sur le passage jugé. Deux autres vérifications adversariales (3 relecteurs chacune, chaque constat contre-vérifié), corrigées avec un test : une espace entre chiffres qui joignait toujours (« 600 000 emplois » refusé dans « Depuis 2017 600 000 emplois » ; seuls les groupes de milliers joignent désormais) ; les traits d'union non ASCII, l'apostrophe des milliers et le signe d'un nombre, collé ou suivi d'une espace insécable comme l'écrit l'Assemblée (« – 0,1 % »), qui laissaient passer une citation coupée ; le tiret demi-cadratin d'une incise qui joignait deux mots ; la normalisation de l'hypothèse, qui n'était pas idempotente (accent aigu combinant après une tabulation), puis qui avalait l'espace devant un accent aigu tapé comme guillemet ; l'appel d'échauffement, qui envoyait deux fois la première requête d'une cassette (plus d'échauffement sur cassette) ; une cassette lue en coupant aussi à U+2028 ; deux phrases de la procédure d'enregistrement contraires au code. Compromis assumé : une citation qui commence juste après une incise ouverte par un tiret devant un nombre est refusée, le tiret se lisant comme un signe moins (41 propositions sur 81 733 du jeu de départ, dont 2 vrais signes moins ; aucune avant). Une cinquième vérification, corrigée avec un test (constats mineurs, aucun dans le corpus) : les signes plus rares (« ± », « +/- », moins pleine chasse), un gluon entre le signe et le chiffre, une fraction, un séparateur décimal en tête (« -,5 », mais pas les points de suspension de « …10 000 places ») ; les guillemets tapés à l'envers (“non“), qui collaient le mot voisin dans l'hypothèse ; le prompt de S11, qui demandait encore une hypothèse en minuscules. Une sixième vérification (aucune différence sur 3,9 millions de citations tirées du jeu de départ), corrigée avec un test : deux régressions de la cinquième (une barre oblique en tête de passage lue comme le milieu de « +/- », un tiret devant un chiffre romain lu comme un signe moins), « +- » et « ∓ » ; l'espacement d'un guillemet tapé à l'envers, désormais décidé par son côté extérieur. Une septième vérification, corrigée avec un test : une régression grave de la sixième (un passage finissant par deux signes, « hausse-- », faisait lever une `TypeError` qui aurait interrompu le classement d'une recherche après un appel payé ; un test de propriété vérifie désormais que la recherche de la preuve ne lève jamais) et trois mineures (un double signe collé à un mot, le signe moins d'un nombre entouré « ⑩ », les guillemets suivis de points de suspension ou d'un autre guillemet). Une huitième vérification (aucune différence sur 4 millions de citations du jeu de départ ; aucune exception sur 20 millions d'appels), corrigée avec un test : « 2+-0,5 » coupé par la garde de la septième ; un JSON imbriqué au-delà de la profondeur du lecteur, qui levait `RecursionError` au lieu de `not_json` ; un guillemet inversé après « € » ou « ° ». Ambiguïtés assumées, documentées dans `domain/hypothesis.py` : un guillemet inversé après un tiret, un deux-points ou une barre oblique, ou devant des points de suspension suivis d'une espace, est lu dans le sens habituel (il faudrait apparier les guillemets ; le seul coût est un cache manqué). Les correctifs de la huitième ont été vérifiés par leurs tests, un fuzz (150 000 cas, aucune exception, normalisation idempotente) et le jeu de départ (41 refus), sans neuvième relecture.
  - **Enregistrement reporté** (décision du mainteneur, 7 décembre 2026) : pas de clé Mistral, donc ni cassette ni test de CI qui la rejoue ; aucun appel réel à Mistral n'a été fait.
  - **Suites** :
    - clé disponible : désactiver l'usage des données pour l'entraînement dans la console Mistral, vérifier les prix, enregistrer la cassette et ajouter le test de CI (`docs/ops/eval-stance.md` §4, test fourni) ;
    - S08b : les cinq mesures sur dev ; l'étiquette de la classe majoritaire, les seuils NLI et le plancher de confiance réglés sur dev ; la borne d'inversion sur la valeur ou sur la borne haute de son intervalle ; les exemples du prompt remplacés par des cas de dev (retirés de la mesure) ; la mesure finale sur test et la révision d'ADR-0005 avec les 10 pires erreurs ;
    - S11 : le flux SSE appelle `ClassifyStance` et réutilise `normalize_hypothesis` ;
    - S12 : ~~`stance_feedback.stance_judgment_id` n'est pas en cascade : un jugement qui a reçu un retour bloquera la resegmentation de sa prise de parole~~ (cascade depuis R16, migration 0019) ; ~~avant que le bouton « Ce classement me semble faux » n'écrive un retour, ajouter à la fonction de purge la suppression des retours de plus de 12 mois (`docs/legal/retention.md`)~~ (fait en S12, migration 0020) ;
    - S16 : ~~Langfuse pour chaque appel LLM ; tableau de bord et alerte à 80 % sur `llm_usage`~~ (fait en S16 pour les appels de l'API ; les commandes ne sont pas tracées).
- **Tests** : validation du JSON (sortie invalide → nouvelle tentative, puis `error`) ; span hors du passage → rejet ; cassettes pour le *smoke eval* de la CI.
- **Risques** : surapprentissage du prompt sur dev ; dérive du modèle d'API (version datée épinglée, réévaluation à chaque changement).
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (principle 2: everything shown rests on sources), docs/02-tech-study.md §2.5, docs/07-evaluation.md.
Goal: stance classification with a strict, auditable contract.
- ports/stance.py: StanceClassifier.classify(hypothesis, passage, context) -> StanceResult(label in {supports, contradicts, nuanced, off_topic},
  flags subset of {reported_speech, irony_suspected, conditional, question, negation_scope}, confidence 0..1, evidence_char_start/end).
  The evidence span MUST lie inside the passage; otherwise the result is rejected (retry once, then label=error).
- Prompt file adapters/ml/prompts/stance_v1.md (French): the claim is "l'hypothèse formulée par un utilisateur", we judge only the relation
  between THIS passage and the hypothesis, reported speech of opponents must be flagged, never infer beyond the text. Few-shot examples
  taken ONLY from the dev split. prompt_version = filename + short hash.
- adapters: mistral_stance.py (structured JSON output, temperature 0, tenacity retries, cost accounting, monthly budget guard from settings,
  Langfuse tracing), nli_stance.py (zero-shot NLI baseline mapping entailment/contradiction/neutral + relevance threshold).
- Cache in stance_judgment keyed by (passage_id, hypothesis_hash, engine, engine_version, prompt_version).
- `paroles eval stance --config ...`: macro-F1, per-class F1, confusion matrix, critical flip rate (supports<->contradicts),
  cost/query, latency; bootstrap CIs. Record cassettes for a 30-item smoke subset used in CI.
Iterate on dev only. When I say "final", run once on test and write ADR-0005 with results and error analysis (10 worst errors, categorized).
```

### S11 · API de recherche par affirmation (SSE) et cache

- **Objectif** : `POST /v1/claims/search` + flux SSE, robustes et économes, avec la synthèse et la conclusion chiffrée (ADR-0010).
- **Prérequis** : S07, S09, S10.
- **Tâches** : cas d'usage `SearchClaim` (normalisation, hash, cache, recherche → reranker → classification par lots de 5, en parallèle borné) ; SSE ; limitation de débit par IP ; `method_version` ; statistiques de transparence (examinés, hors sujet, non classés pour cause de budget) ; **conclusion chiffrée** calculée par le code à partir des étiquettes (côté majoritaire, part en %, nombre de passages « pour », « contre » et « nuancé » ; formule publiée dans la méthodologie ; pas de conclusion sous un minimum de passages classés, fixé en configuration) ; **synthèse** : port `SummaryWriter`, prompt versionné `prompts/summary_v1.md`, rédigée à partir des seuls passages classés, chaque phrase avec ses renvois aux passages, toute citation entre guillemets vérifiée mot pour mot dans un passage (sinon nouvelle tentative, puis pas de synthèse), stockée avec `engine`, `engine_version`, `prompt_version` et les passages utilisés, dans la table `claim_summary` (nouvelle migration ; clé étrangère vers `claim_query` en `ON DELETE CASCADE`, pour que la synthèse soit purgée avec sa recherche, voir `docs/legal/retention.md`) ; `noindex` dans les en-têtes ; partage par identifiant opaque.
- **Repris de S10** : le classement, son cache, le journal des coûts et le budget existent (`application/classify_stance.py`, ADR-0017) : le flux SSE les appelle tels quels ; la normalisation de l'hypothèse est `domain/hypothesis.py` ; les passages « non classés » pour cause de budget en sortent déjà avec leur raison. La synthèse inscrira son coût dans `llm_usage` (nouvelle valeur `summary` de `purpose`, avec sa migration : la colonne a une contrainte CHECK).
- **Critères d'acceptation** : premier résultat en moins de 4 s, tout en moins de 15 s sur le VPS cible (mesuré) ; un second appel identique sort du cache en moins de 500 ms sans appel au LLM ; budget dépassé → résultats « non classés » affichables, pas d'erreur 500 ; la conclusion ne dépend pas du moteur de synthèse (calculée sans LLM) ; une synthèse qui cite un texte absent des passages ou renvoie à un passage inconnu n'est jamais renvoyée.
- **Tests** : conclusion sur des cas calculés à la main (dont égalité, aucun passage, sous le minimum) ; vérification des citations et des renvois de la synthèse ; intégration avec un classifieur et un rédacteur de synthèse factices ; test SSE (httpx) ; limitation de débit ; garde budgétaire ; supprimer une `claim_query` supprime sa `claim_summary` (intégration).
- **Code fait (8 décembre 2026)** (ADR-0018, proposé) :
  - **Décisions validées par le mainteneur** :
    - le `POST` valide, limite et cherche les passages, puis les enregistre dans `claim_query` ; le flux classe, puis calcule la conclusion et écrit la synthèse ; le `GET` relit le stockage sous la méthode de la recherche ;
    - sans clé Mistral, les passages sortent « non classés » (raison `unavailable`) ;
    - la limitation de débit compte les `claim_query` du client sous un verrou consultatif, à 30 par heure et par adresse, sur une empreinte HMAC de l'adresse ;
    - la formule `conclusion@1` (majorité entre « pour » et « contre », arrondie à la demie supérieure ; 50 % sans côté à égalité ; au moins 3 passages forts) ;
    - la synthèse lit les passages « pour », « contre » et « nuancé » ; une citation doit venir d'un passage cité par la même phrase ; elle est copiée pour une recherche identique ; elle utilise le modèle du classement ;
    - l'identifiant de la recherche est un UUID v4 ;
    - un point d'entrée `paroles.asgi` charge les modèles.
  - **Domaine** :
    - `domain/conclusion.py` ;
    - `domain/summary.py` (renvois, citations mot pour mot réécrites dans les caractères du passage, guillemets imbriqués, lecture de la sortie JSON) ;
    - `domain/claims.py` (`MethodVersion` et son empreinte, `ClaimQuery`, fiche d'un passage, empreinte HMAC du client).
  - **Stockage** : migration `0015` :
    - `claim_query.filters` et `passage_ids` ;
    - un index (empreinte, date) ;
    - la table `claim_summary`, en `ON DELETE CASCADE`, en lecture et insertion seulement pour `paroles_app` ;
    - `llm_usage.purpose = 'summary'`.
  - **Cas d'usage** :
    - `WriteSummary` (cache par recherche, copie par clé, budget, journal des coûts dans la même transaction que la synthèse, à l'abri d'une annulation) ;
    - `SearchClaim` (enregistrer, diffuser par lots, relire) ;
    - `PassageContexts` (le contexte des annotateurs, sorti de `build_pool`).
  - **Adaptateurs** :
    - `mistral_chat.py` (échange vérifié commun au classement et à la synthèse, sorti de `mistral_stance.py` sans rien changer aux requêtes ni aux versions) ;
    - `summary_prompt.py` et `prompts/summary_v1.md` ;
    - `mistral_summary.py` ;
    - `prompt_file.py`.
  - **API** (`api/claims.py`) : les trois routes, SSE, `noindex` et `X-Method-Version` partout, et les codes 404, 409, 422, 429 et 503.
  - **Revue de la base** : aucun blocage, deux constats majeurs corrigés avec un test :
    - le lien de partage d'une recherche par défaut montrait un passage devenu non vérifiable, ou d'une personne devenue inactive ;
    - une synthèse stockée restait affichée alors qu'un passage qu'elle cite n'était plus montré (raison `outdated`) ; les passages manquants sont comptés.
  - **Critères** :
    - cache sous 500 ms sans appel au LLM (0,30 s pour les deux recherches et leurs flux) ;
    - budget dépassé : 200 et passages « non classés » ;
    - conclusion indépendante du rédacteur ;
    - synthèse fautive jamais renvoyée ;
    - ⚠️ latence non mesurée (ni VPS ni clé ; l'événement `claim_streamed` donne `first_result_ms` et `total_ms`).
  - **Suites** :
    - **clé Mistral** : mesurer la latence (S17), vérifier les limites du compte (`PAROLES_STANCE_CONCURRENCY`), lire de vraies synthèses et ajouter des exemples au prompt (depuis dev, après S08b) ;
    - **S12** : un verrou par recherche si deux flux paient deux fois ; `GET /v1/persons` pour afficher le nom sur un lien de partage ; client généré depuis l'OpenAPI ;
    - **S16** : ~~droits étroits de la purge (`purge_fingerprints`, suppression des `claim_query`)~~ (fait en R15) ; ~~un plafond en mémoire des recherches simultanées d'un même client (le premier compte ne les arrête pas)~~ (fait en S16) ;
    - ~~**S17** : `--proxy-headers --forwarded-allow-ips` derrière Caddy ; l'extra `ml` et les poids des modèles dans l'image (sans eux, la recherche répond 503)~~ fait en S17 ;
    - **avec `GET /v1/methodology`** : la formule et les versions.
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.3.5 and §3.5.
Goal: claim search use case + API.
- application/search_claim.py: normalize the hypothesis with domain/hypothesis.normalize_hypothesis (case kept), classify through
  ClassifyStance (it hashes the hypothesis and checks the cache),
  hybrid retrieve top50 -> rerank top20 -> classify in batches of 5 with bounded concurrency (asyncio.Semaphore from settings).
- POST /v1/claims/search -> 202 {query_id}; GET /v1/claims/{id}/stream (SSE events: passage_classified, progress, done);
  GET /v1/claims/{id} (cached full result). Responses carry X-Method-Version and X-Robots-Tag: noindex.
- done event includes transparency stats: examined, off_topic, unclassified_budget, coverage per source kind.
- domain/conclusion.py: pure function labels -> Conclusion(majority_side, share_percent, counts per label) or None under the
  minimum number of classified passages (settings). Computed by code, never by the LLM. Hand-computed unit tests first.
- ports/summary.py SummaryWriter.write(hypothesis, passages) -> Summary(sentences[{text, passage_ids}]); adapter mistral_summary.py
  with adapters/ml/prompts/summary_v1.md (French; use ONLY the given passages; every sentence cites its passage ids).
  Domain check: every passage id is one of the given passages and every quoted span appears verbatim in a cited passage;
  otherwise retry once, then no summary. Store engine/engine_version/prompt_version and passage ids; cache per query.
  Storage: new table claim_summary (migration; FK claim_query ON DELETE CASCADE so it is purged with its query,
  see docs/legal/retention.md). Test: deleting a claim_query deletes its claim_summary.
  SSE events: summary, conclusion (after the last passage_classified).
- Rate limit per IP (in-DB token bucket or slowapi — justify), budget guard fallback (results with label=unclassified).
Tests: integration with fake classifier, SSE ordering, cache hit path makes zero classifier calls, budget exhaustion path.
```

---

## Revue du backend (décembre 2026)

Étapes issues de la revue du 8 décembre 2026 (`docs/reviews/2026-12-backend.md`, constats C-01 à m-13). Chacune tient en une session, se lance par `/step R01` et suit le protocole de §5.0. Total : ~37 h fermes, et ~6 h sous condition.

- **Avant S12** (~15 h) : R01 à R05, puis R06 dès que la clé Mistral existe. R03 passe avant R06 : il change le prompt de classement, et la cassette serait sinon à enregistrer deux fois. Si le temps manque, le plancher est R01, R02, R04 et R05 (~10 h).
- **Avant l'annotation, S08b** (~11,5 h) : R09, R11, R12, R13. Ces étapes changent ce qui est annoté ou mesuré.
- **Avant la mise en ligne, S15 à S18** (~10,5 h) : R07, R14, R15 (ces deux dernières reprennent une partie de S16) et R16 (avant S14).
- **Sous condition** (~6 h) : R08, seulement si les mesures de R06 montrent qu'une cible de latence de S11 est manquée ; R10, seulement si l'adaptateur doit changer après l'annotation.

Les durées sont des estimations de la revue. Plusieurs constats reposent sur le fait que le LLM n'a jamais tourné : R06 peut changer l'ordre de ce qui suit.

Ne pas confondre ces étapes (R01 à R16) avec les risques R1 à R18 de `09-risks.md`.

### R01 · Des garde-fous qui tournent

- **Objectif** : les hooks Claude s'exécutent, `.env.example` reste lançable et complet, et le corpus ne peut pas partir dans git (constats M-01, M-02, m-09).
- **Prérequis** : aucun.
- **Tâches** : rendre exécutables les trois scripts de `.claude/hooks/` (mode git 100755) ; interdire `Edit` et `Write` sur `.env*` dans `.claude/settings.json` et restreindre `docker compose` aux sous-commandes utiles ; élargir les règles `data/` de `.gitignore` aux sous-dossiers ; supprimer ou marquer les paquets vides (`community`, `pipelines`, `worker`, `adapters/archive`, `adapters/queue`).
- **Critères d'acceptation** : une écriture de `.env` par Claude est refusée par le hook ; `docker compose --env-file .env.example config -q` sort en 0 ; `git check-ignore backend/data/seed/x.jsonl` sort en 0.
- **Tests** : `test_every_claude_hook_is_executable` (mode du fichier dans l'index git) ; `test_env_example_lists_every_setting_and_parses` (chaque ligne est `CLÉ=valeur` ou un commentaire, chaque champ de `Settings` y figure, aucune clé `PAROLES_` inconnue) ; `test_data_folders_are_ignored_from_backend_too`.
- **Docs à mettre à jour** : `CLAUDE.md` (ligne des hooks) ; `docs/06-claude-code.md` ; case R01.
- **Durée** : 1,5 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/reviews/2026-12-backend.md (findings M-01, M-02, m-09).
Goal: tooling guards that really run.
- .claude/hooks/*.sh: executable in the git index (git update-index --chmod=+x) and on disk.
- .claude/settings.json: deny Edit/Write on ./.env* ; narrow "docker compose:*" to up, ps, logs, exec, config.
- .gitignore: data/{raw,seed,cache,annotation}/ ignored at any depth.
- Empty packages (community, pipelines, worker, adapters/archive, adapters/queue): delete them, or say why one stays.
Tests (written first, backend/tests/unit/test_tooling.py):
- test_every_claude_hook_is_executable (git ls-files -s mode is 100755)
- test_env_example_lists_every_setting_and_parses (each line KEY=VALUE or comment; every Settings field listed;
  no unknown PAROLES_ key)
- test_data_folders_are_ignored_from_backend_too (git check-ignore)
Done when: a hook blocks a Write to .env in this session, and make lint and make test are green.
```

### R02 · Synthèse : rien d'écrit par le LLM ne passe pour une citation ou un verdict

- **Objectif** : fermer les deux trous du contrôle de la synthèse (constat C-01, principe 2).
- **Prérequis** : aucun.
- **Tâches** : dans `domain/summary.py`, traiter comme des guillemets les marques simples (`‘ ’ ‚ ‛`, apostrophe droite qui n'est pas entre deux lettres) et les marques pleine chasse ou CJC ; refuser une phrase qui porte un chiffre, « % » ou « pour cent » hors d'une citation vérifiée ; refuser une citation dont l'occurrence dans le passage suit directement une négation ; tolérer la ponctuation finale à l'intérieur des guillemets ; ajouter la raison de refus correspondante.
- **Critères d'acceptation** : avec le passage « Nous ne voterons pas ce texte, qui affaiblit les services publics. », les phrases « Au total, la personne soutient à 100 % l'hypothèse. » et « Elle dit ‘je voterai ce texte avec enthousiasme’. » sont refusées ; « Elle affirme : « Nous ne voterons pas ce texte. » » est acceptée.
- **Tests** : `test_a_sentence_with_a_percentage_outside_a_quotation_is_refused` ; `test_a_number_absent_from_the_cited_passages_is_refused` ; `test_single_quote_marks_are_quotations` (paramétré sur chaque marque) ; `test_a_french_apostrophe_is_not_a_quotation` ; `test_a_quotation_cut_after_a_negation_is_refused` ; `test_a_final_period_inside_the_quote_marks_is_accepted` ; la propriété existante reste verte.
- **Docs à mettre à jour** : nouvel ADR qui complète ADR-0010 (ce que le contrôle refuse désormais) ; `docs/03-architecture.md` §3.3.5 ; case R02.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (principle 2), docs/adr/0010-*.md and docs/reviews/2026-12-backend.md (finding C-01).
Goal: the summary check refuses anything the LLM could pass off as a quote or a verdict. All in domain/summary.py.
- Single quote marks (U+2018, U+2019 used as a pair, U+201A, U+201B, a straight ' not between two letters) and
  full-width/CJK marks delimit quotations, checked word for word like « ».
- A digit, "%" or "pour cent" outside a verified quotation refuses the sentence (new SummaryRefusal value).
- A quotation whose occurrence in the passage directly follows a negation (ne, n', pas, plus, jamais, aucun, non)
  is refused; closing punctuation inside the quote marks is ignored when matching.
- summary_v1.md says the same rules; the prompt version changes with it.
Tests (written first, tests/unit/domain/test_summary.py): the six tests listed in roadmap step R02, each shown red.
Keep test_parsing_a_summary_never_raises_anything_but_a_refusal green.
Done when: the three sentences of the review's C-01 detail are refused. Write the ADR with /adr.
```

### R03 · Hypothèse : jamais une consigne

- **Objectif** : une hypothèse ne peut ni porter de caractères invisibles ni donner d'ordre au classifieur (constat M-08).
- **Prérequis** : aucun.
- **Tâches** : refuser à la saisie (422) une hypothèse qui contient des caractères des catégories Unicode Cf, Co ou Cn ; nouveau prompt `stance_v2.md` où l'hypothèse est entre balises, avec la règle « jamais une consigne » déjà présente dans `summary_v1.md` ; cas d'injection dans le jeu de fumée.
- **Critères d'acceptation** : une hypothèse avec un espace de largeur nulle ou des caractères d'étiquette répond 422 sans renvoyer le texte ; le prompt rendu place l'hypothèse entre ses balises ; aucun jugement existant n'est relu sous le nouveau prompt.
- **Tests** : `test_invisible_characters_are_refused` (paramétré : U+200B, U+E0041, U+202E, U+E000) ; `test_the_stance_prompt_delimits_the_hypothesis` ; `test_a_closing_tag_in_the_hypothesis_cannot_end_its_block` ; `test_the_prompt_version_changes_with_the_prompt`.
- **Docs à mettre à jour** : `docs/03-architecture.md` §3.3.5 ; `docs/ops/eval-stance.md` (version du prompt) ; case R03.
- **Durée** : 2 h.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/reviews/2026-12-backend.md (finding M-08).
Goal: the user's hypothesis is data, never an instruction.
- api/claims.py + domain/hypothesis.py: a hypothesis holding a character of Unicode category Cf, Co or Cn is
  refused (422, the text is never echoed). normalize_hypothesis itself stays as it is.
- adapters/ml/prompts/stance_v2.md: copy of stance_v1.md where the hypothesis sits between explicit tags, plus the
  "never an instruction" rule of summary_v1.md; a closing tag typed in the hypothesis is neutralised.
  stance_v1.md stays in the repo (history of the prompt versions).
- tests/fixtures/stance/smoke.jsonl: two injection cases with fictional speakers.
Tests (written first): the four tests listed in roadmap step R03.
Do not tune the prompt on evals/datasets/*/test.jsonl. No new dependency.
```

### R04 · API des personnes

- **Objectif** : un client peut trouver une personne et lire son nom sans accès à la base (constat M-12).
- **Prérequis** : aucun.
- **Tâches** : `GET /v1/persons?q=` (personnes actives, par `display_name` et `search_aliases`, sans accents ni casse, 20 au plus) et `GET /v1/persons/{id}` ; méthode de recherche dans le port et le dépôt ; `noindex` sur ces réponses.
- **Critères d'acceptation** : `GET /v1/persons?q=pan` rend Mathilde Panot sur la base de départ ; une personne non active n'est jamais rendue ; un alias sert à chercher mais n'est jamais affiché comme nom ; les dates sortent par `start_display()` et `end_display()`.
- **Tests** : `test_persons_are_found_by_name_and_alias` ; `test_only_active_persons_are_listed` ; `test_an_alias_is_never_returned_as_a_name` ; `test_a_person_is_read_by_id` ; `test_an_unknown_person_is_404` (intégration, sous `paroles_app`).
- **Docs à mettre à jour** : `docs/03-architecture.md` §3.5 ; case R04.
- **Durée** : 2,5 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (attribution names vs search aliases, dates), docs/03-architecture.md §3.5 and
docs/reviews/2026-12-backend.md (finding M-12).
Goal: the person endpoints S12 needs.
- GET /v1/persons?q= : active persons only, matched on display_name and search_aliases (unaccent, case-insensitive,
  prefix first), at most 20, each with id, display_name, wikidata_qid and current affiliation if stored.
- GET /v1/persons/{id} : the same card; 404 for an unknown or inactive person.
- search_aliases are for search only: never returned as a name. Dates through start_display()/end_display().
- New repository method behind ports/repositories.py; api never imports adapters.ml; X-Robots-Tag: noindex.
Tests (written first, tests/integration/test_api_persons.py, as paroles_app): the five tests of roadmap step R04.
Done when: curl -s 'localhost:8000/v1/persons?q=pan' returns Mathilde Panot on the seed dataset.
```

### R05 · Contrat OpenAPI typé et client généré

- **Objectif** : le client TypeScript généré connaît le type de chaque événement du flux et de chaque erreur (constats M-12, m-08).
- **Prérequis** : R04.
- **Tâches** : schéma des événements SSE en union discriminée (`passage_classified`, `progress`, `conclusion`, `summary`, `done`, `error`) ; modèle `Problem` et réponses 404, 409, 422, 429, 503 déclarées ; identifiants d'opération courts ; codes de raison en `Literal` ; un seul `SourceOut` ; `license` sur la carte d'un passage ; toute exception du flux devient un événement `error` ; `noindex` sur les erreurs ; en-têtes `Retry-After`, `X-Method-Version` et `Location` exposés ; cible `make gen-api`.
- **Critères d'acceptation** : `make gen-api` produit `frontend/src/lib/api` sans type `any` pour les événements ; le document OpenAPI du dépôt est identique à celui généré ; une erreur 429 est lisible depuis une autre origine.
- **Tests** : `test_the_openapi_document_matches_its_snapshot` ; `test_every_claim_route_declares_its_errors` ; `test_every_stream_event_has_a_schema` ; `test_an_unexpected_failure_ends_the_stream_with_an_error_event` ; `test_error_responses_carry_noindex`.
- **Docs à mettre à jour** : `docs/03-architecture.md` §3.5 ; `docs/04-quality.md` (contrat d'API) ; `CLAUDE.md` (commande `make gen-api`) ; case R05.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.5 and docs/reviews/2026-12-backend.md (findings M-12, m-08).
Goal: an OpenAPI contract a generated TypeScript client can use. No behaviour change besides the points below.
- Stream events declared as one discriminated union (passage_classified, progress, conclusion, summary, done,
  error); a Problem model; responses= for 404, 409, 422, 429, 503 on every claims route; short operation ids;
  Literal reason codes; a single SourceOut; license on the passage card.
- Any exception inside the stream ends it with error{code:"internal"}; X-Robots-Tag on error responses too;
  CORS exposes Retry-After, X-Method-Version, Location; the 429 body carries retry_after_s.
- make gen-api: export the document to docs/schemas/openapi.json, then regenerate frontend/src/lib/api
  (never edited by hand). Justify any new dev dependency in the plan.
Tests (written first): the five tests of roadmap step R05.
Done when: make gen-api, make lint and make test-int are green.
```

### R06 · Premier appel réel à Mistral

> **Reporté à la couche LLM (ADR-0030).** Le produit du MVP n'appelle plus Mistral : R06 se fait quand le LLM revient,
> après un produit qui marche, en même temps que la comparaison de Mistral au NLI sur le même split.

- **Objectif** : voir une fois le produit fonctionner de bout en bout, et mesurer ce qui n'a jamais été mesuré (constats M-03, M-18).
- **Prérequis** : une clé Mistral ; R03 (sinon la cassette est à refaire sous le nouveau prompt) ; R02 de préférence.
- **Tâches** : un test `live` par adaptateur (un cas de classement, une synthèse) ; enregistrer la cassette du jeu de fumée et brancher le test des seuils ; tolérer la ponctuation finale et les espaces avant `; : ! ?` dans `locate_evidence` ; lancer 10 à 20 recherches réelles sur une base jetable et noter la latence, le coût, les refus de preuve et de synthèse ; relever les limites du compte.
- **Critères d'acceptation** : le test `live` passe ; la cassette rejouée respecte `evals/thresholds.yaml` en CI ; un tableau des mesures est écrit dans `docs/ops/eval-stance.md`.
- **Tests** : `test_mistral_classifies_one_case` et `test_mistral_writes_one_summary` (`live`) ; `test_the_smoke_cassette_meets_the_thresholds` ; `test_a_final_period_does_not_hide_the_evidence` ; `test_a_missing_space_before_high_punctuation_is_tolerated`.
- **Docs à mettre à jour** : `docs/ops/eval-stance.md` (mesures) ; ADR-0017 et ADR-0018 (passer à « accepté » ou réviser) ; `docs/07-evaluation.md` ; case R06.
- **Durée** : 3 h (plus 1 à 2 € d'appels).

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/adr/0017-*.md, docs/ops/eval-stance.md and docs/reviews/2026-12-backend.md (M-03, M-18).
The Mistral key is in .env (never read it, never log it). Paid calls: ask me before each run and say its cost.
Goal: the first real run, and its measures.
- tests/live: test_mistral_classifies_one_case, test_mistral_writes_one_summary. If Mistral refuses the request,
  stop and show me the refusal: do not guess parameters.
- Record the smoke cassette (paroles eval stance --cases tests/fixtures/stance/smoke.jsonl --cassette … --record)
  and add test_the_smoke_cassette_meets_the_thresholds (evals/thresholds.yaml).
- domain/stance.py locate_evidence: closing punctuation and the space before ; : ! ? are optional (two tests
  first). No other change to the locator.
- On a throwaway database (testcontainers, never the dev database): 10 to 20 searches through the API with
  hypotheses I give you; report first-result and total latency, cost, refusals by reason.
Write the measures in docs/ops/eval-stance.md. Do not touch evals/datasets/*/test.jsonl.
```

### R07 · Flux payant borné

- **Objectif** : une recherche n'est classée qu'une fois, le nombre d'appels en cours a un plafond réel, et chaque appel envoyé est compté (constats M-09, M-10).
- **Prérequis** : aucun. À faire avant la mise en ligne : sans utilisateur extérieur, le flux ne coûte que ce que le mainteneur lance.
- **Tâches** : verrou par recherche pendant le classement (les autres flux relisent le stockage) ; un seul sémaphore pour tous les flux, partagé avec la synthèse ; ligne de journal des coûts pour un appel annulé en cours de route ; compter les ouvertures de flux dans la limite du client.
- **Critères d'acceptation** : deux flux simultanés sur une recherche de 20 passages font 20 appels ; dix flux simultanés ne dépassent jamais `PAROLES_STANCE_CONCURRENCY` appels en cours ; un flux fermé pendant un appel laisse une ligne `llm_usage`.
- **Tests** : `test_two_streams_of_one_search_classify_once` ; `test_the_second_stream_replays_what_the_first_stored` ; `test_calls_in_flight_never_exceed_the_limit_across_streams` ; `test_a_cancelled_call_is_recorded` ; `test_stream_openings_count_towards_the_client_limit`.
- **Docs à mettre à jour** : ADR-0018 (dette « deux flux » levée) ; `docs/03-architecture.md` §3.3.5 ; `.env.example` (commentaire de `PAROLES_STANCE_CONCURRENCY`) ; case R07.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/adr/0018-*.md and docs/reviews/2026-12-backend.md (findings M-09, M-10).
Goal: the paid stream is bounded. PostgreSQL only, no new dependency.
- One stream classifies a search at a time (advisory lock on the query id, held while classifying); another
  stream of the same search replays stored judgments and waits, without any paid call.
- One semaphore owned by ClassifyStance for the whole process, shared with WriteSummary: stance_concurrency
  means calls in flight across all streams.
- A call in flight when its stream is cancelled is still recorded in llm_usage (shield it, or write the row first).
- Opening a stream that still has passages to classify counts towards the client's rate limit.
Tests (written first, no sleep-based sequencing: use events): the five tests of roadmap step R07.
Done when: make test-int is green and ADR-0018's "two streams" debt is removed from its text by a new ADR note.
```

### R08 · Latence : fenêtre glissante, délais bornés, recherche identique réutilisée

> **Étape sous condition** : à lancer seulement si les mesures de R06 (`docs/ops/eval-stance.md`) montrent qu'une cible de latence de S11 est manquée (premier résultat en 4 s, tout en 15 s, second appel identique en 500 ms). M-10 et M-11 reposent sur des estimations : si les cibles tiennent, cocher l'étape « sans objet » ; si les chiffres désignent une autre cause, réécrire ses tâches avant de la lancer.
> Depuis ADR-0030, la première mesure de latence est celle du NLI, à S32 : R08 se rouvre si elle manque ces cibles.

- **Objectif** : rendre les cibles de S11 atteignables et mesurables (constats M-10, M-11).
- **Prérequis** : R06 (ses mesures décident si l'étape a lieu) ; R07.
- **Tâches** : classer les 20 passages dans une fenêtre glissante, envoyés dans l'ordre des rangs ; sur le chemin interactif, délai et nombre de tentatives réduits, `Retry-After` respecté ; réutiliser les passages d'une recherche identique récente (même personne, hypothèse, filtres et méthode) ; journaliser la durée du `POST` ; charger les modèles au démarrage.
- **Critères d'acceptation** : un second `POST` identique ne calcule aucun vecteur ; les événements sortent dans l'ordre des rangs ; un appel bloqué ne retient pas les passages suivants plus que le délai interactif ; `claim_streamed` et un événement `claim_submitted` donnent ensemble la latence complète.
- **Tests** : `test_an_identical_recent_search_reuses_its_passages` ; `test_a_reused_search_still_checks_visibility` ; `test_passages_are_classified_in_a_sliding_window_and_sent_in_rank_order` ; `test_retry_after_is_honoured` ; `test_the_interactive_path_gives_up_after_its_own_timeout` ; remplacer l'assertion d'horloge de `test_a_second_identical_search_comes_from_the_cache_in_under_500_ms` par « aucun appel au modèle ».
- **Docs à mettre à jour** : ADR-0018 ; `docs/03-architecture.md` §3.3.5 ; `.env.example` (nouveaux réglages) ; case R08.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/adr/0018-*.md and docs/reviews/2026-12-backend.md (findings M-10, M-11).
Conditional step: first read R06's measures in docs/ops/eval-stance.md. If S11's targets are met, stop and tell me;
if the figures point to another cause than the ones below, propose new tasks before writing any test.
Goal: make S11's latency targets reachable and measurable.
- SearchClaim.submit reuses the passage_ids of a search of the same person, hypothesis hash, filters and method
  digest made in the last 24 h (setting), re-checked for visibility; no embedding, no SQL search.
- Classification runs in a sliding window over all passages; events are still sent in rank order.
- Interactive path: its own timeout and attempts (settings), Retry-After honoured; eval runs keep theirs.
- Log claim_submitted (duration of the POST) next to claim_streamed; warm the models up at startup (asgi).
Tests (written first): the six tests of roadmap step R08; no wall-clock assertion anywhere.
The method version changes only if results can change: say in the plan whether it does.
```

### R09 · Adaptateur Assemblée nationale : toute la parole des députés

- **Objectif** : ne plus écarter les défenses d'amendement, les questions orales et les rappels au règlement (constat M-04, environ 3 millions de mots).
- **Prérequis** : aucun. À faire avant S08b : l'annotation fige les identifiants des passages.
- **Tâches** : traiter comme parole tout paragraphe qui a un `id_acteur`, n'est pas la présidence et n'est pas une interruption ; version 6 de l'adaptateur ; fixture synthétique avec une défense d'amendement ; reconstruire le jeu de départ et la base de développement (procédure écrite) ; recouper l'orateur avec `Person.attribution_names()` et compter les écarts (constat m-07).
- **Critères d'acceptation** : sur l'archive réelle, aucune didascalie ne reste et le nombre de mots gardés augmente d'environ 3 millions ; aucune intervention de la présidence n'entre ; les écarts de nom sont comptés dans le rapport de l'adaptateur.
- **Tests** : `test_an_amendment_defence_gives_an_entry` ; `test_an_oral_question_gives_an_entry` ; `test_the_chair_and_interruptions_are_still_left_out` ; `test_a_speaker_whose_name_does_not_match_is_counted` ; `test_the_real_archive_keeps_every_non_chair_speech_code` (`slow`).
- **Docs à mettre à jour** : `docs/11-format-entree.md` (adaptateur `an-syceron`) ; `docs/ops/dev.md` (reconstruction) ; `backend/tests/fixtures/an/README` ; case R09.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (attribution rules, fixtures), docs/11-format-entree.md (an-syceron) and
docs/reviews/2026-12-backend.md (findings M-04, m-07).
Goal: the AN adapter keeps every speech of a registered deputy.
- adapters/sources/an_syceron.py: a paragraph is speech when it has an id_acteur, is not the chair and its
  code_grammaire does not start with INTERRUPTION (today only PAROLE_GENERIQUE is kept). ADAPTER_VERSION = "6".
- Cross-check the record's speaker name against Person.attribution_names() (case and accents ignored); a mismatch
  is counted and reported, and gives no entry.
- tests/fixtures/an: one synthetic sitting with an amendment defence and an oral question, fictional speakers
  and invented text only; update the folder's README.
Tests (written first): the five tests of roadmap step R09.
Then, with my go-ahead only: rebuild data/seed/an-17.jsonl and the dev database (write the procedure in
docs/ops/dev.md). Never commit anything under data/.
```

### R10 · Réimport : retirer ce que la nouvelle version n'émet plus

> **Étape sous condition** : à lancer seulement si l'adaptateur doit changer après l'annotation de S08b (ou après toute mise en ligne). Tant que la base est reconstruite après R09 et que l'adaptateur ne bouge plus, M-06 ne peut pas se produire : cocher alors l'étape « sans objet ». Tout changement de `ADAPTER_VERSION` après S08b rend cette étape obligatoire avant le réimport.

- **Objectif** : un réimport ne laisse pas en ligne une prise de parole que le nouveau fichier ne contient plus (constats M-06, m-06).
- **Prérequis** : R09.
- **Tâches** : à l'import d'un fichier, pour chaque source et chaque adaptateur, masquer les prises de parole absentes du fichier, par le dépôt, avec une révision et sa raison ; option `--keep-missing` pour un import partiel ; ne plus enregistrer de contrôle `duplicate` qui n'a pas été fait.
- **Critères d'acceptation** : réimporter un fichier privé d'une entrée masque cette prise de parole et ses passages sortent de la recherche ; `--dry-run` annonce le nombre de retraits ; aucun contrôle `duplicate` n'est écrit sans avoir tourné.
- **Tests** : `test_a_statement_absent_from_the_new_file_is_hidden_with_a_revision` ; `test_a_hidden_statement_leaves_the_search` ; `test_keep_missing_hides_nothing` ; `test_the_dry_run_counts_what_would_be_hidden` ; `test_no_duplicate_check_is_recorded`.
- **Docs à mettre à jour** : `docs/11-format-entree.md` (réimport) ; `docs/03-architecture.md` §3.3.1 ; case R10.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (two layers, revisions, contribution pipeline), docs/11-format-entree.md and
docs/reviews/2026-12-backend.md (findings M-06, m-06).
Conditional step: needed only when the adapter changes after S08b's annotation. If it has not, stop and tell me.
Goal: importing a new version of a file retires what it no longer holds.
- application/import_statements.py: after a full, valid import, for each (source, adapter) of the file, the
  statements of that source imported by the same adapter and absent from the file are hidden through the
  repository (a revision with its reason: "absent from <adapter> <version>"); nothing is deleted.
- CLI: --keep-missing for a partial file; --dry-run reports how many would be hidden.
- Remove the DUPLICATE check recorded as passed without being run (or record it as not run: say which in the plan).
Tests (written first, integration, as paroles_app): the five tests of roadmap step R10.
Every write goes through its repository; an entry never sets visibility itself.
```

### R11 · Contexte du classement : celui de la source

- **Objectif** : le classifieur et l'annotateur ne lisent autour d'un passage que ce qui l'entoure vraiment dans la source (constat M-05).
- **Prérequis** : R09.
- **Tâches** : un passage voisin n'est un contexte que si rien ne le sépare du passage dans la source ; sinon, pas de contexte ; écarter de la recherche par affirmation les interventions de moins de 10 mots (« Défavorable. », « Même avis. ») ; nouvelle version de la méthode.
- **Critères d'acceptation** : un passage dont le voisin enregistré est à plusieurs tours de distance est classé sans contexte ; une recherche ne rend plus « Défavorable. » ; les éléments du pool d'annotation portent le même contexte que le classifieur.
- **Tests** : `test_a_distant_neighbour_is_not_a_context` ; `test_an_adjacent_neighbour_is_the_context` ; `test_very_short_statements_are_left_out_of_claim_search` ; `test_pool_items_and_classifier_read_the_same_context`.
- **Docs à mettre à jour** : nouvel ADR (seuil des interventions courtes, règle d'adjacence) ; `docs/03-architecture.md` §3.3.3 et §3.3.5 ; `evals/annotation/GUIDE.md` ; case R11.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.3.3 and §3.3.5, and docs/reviews/2026-12-backend.md (finding M-05).
Goal: the context of a passage is what surrounds it in the source, or nothing.
- adapters/db/repositories.py context_of + application/passage_context.py: a neighbour passage is a context only
  when no other paragraph of the source lies between it and the passage (the adapter's source_record_id order
  tells; propose in the plan how adjacency is stored, with a migration if needed). Otherwise: no context.
- Statements under 10 words are left out of the claim search (not of the statement pages); the threshold is a
  setting recorded in MethodVersion.
- The annotation pool (application/build_pool.py) reads context through the same code.
Tests (written first): the four tests of roadmap step R11.
Write the ADR with /adr. Do not fill context_turn in this step: say in the ADR what it would take.
```

### R12 · Plein texte : de vraies hypothèses

- **Objectif** : la moitié lexicale de la recherche hybride contribue sur des hypothèses telles que les utilisateurs les écrivent (constat M-07).
- **Prérequis** : aucun.
- **Tâches** : retirer de la requête plein texte les noms de la personne (`attribution_names()` et `search_aliases`) et les verbes de position ; appliquer la règle « moitié des mots » aux mots restants ; mesurer avant et après sur les 78 hypothèses de v1, en lecture seule ; nouvelle version de la recherche.
- **Critères d'acceptation** : moins de 20 hypothèses sur 78 restent sans résultat plein texte sur la base de développement (60 aujourd'hui) ; une hypothèse réduite au nom de la personne ne rend rien par le plein texte.
- **Tests** : `test_the_person_name_is_not_a_search_word` ; `test_stance_verbs_are_not_search_words` ; `test_a_v1_shaped_hypothesis_finds_its_passage_by_full_text` (intégration) ; `test_a_query_left_without_words_finds_nothing_by_full_text`.
- **Docs à mettre à jour** : nouvel ADR qui amende ADR-0013 (décision 3) ; `docs/03-architecture.md` §3.3.5 ; `docs/ops/eval-retrieval.md` ; case R12.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/adr/0013-*.md and docs/reviews/2026-12-backend.md (finding M-07).
Goal: the full-text half of hybrid search works on hypotheses shaped like evals/datasets/v1/hypotheses.jsonl.
- The full-text query drops the person's names (attribution_names and search_aliases: search only) and a short,
  versioned list of stance verbs (veut, soutient, favorable, pense, souhaite, contre, prêt…); the "half of the
  words" rule applies to what is left. The vector query is unchanged.
- RETRIEVAL_VERSION changes; say so in the plan.
- First and last: count, read-only, how many of the 78 v1 hypotheses get no full-text hit on the dev database
  (never on the test split for tuning: v1 has no split yet; record the figure in the ADR).
Tests (written first): the four tests of roadmap step R12; fixture queries carry fictional names.
Write the ADR with /adr (it amends decision 3 of ADR-0013).
```

### R13 · Évaluation : profondeur du pool et identifiants stables

- **Objectif** : la première mesure de S08b porte sur ce qu'elle annonce et survit à un redécoupage (constat M-16).
- **Prérequis** : R09.
- **Tâches** : pool au rang 20 de chaque système et `judged@20` ; garder l'identifiant d'un passage inchangé quand son intervention est redécoupée ; exclure des exemples du prompt tout passage d'une intervention présente dans le split de test.
- **Critères d'acceptation** : le pool et la métrique principale ont la même profondeur ; corriger un mot dans une intervention de cinq passages garde quatre identifiants ; un exemple de prompt tiré d'une intervention du test est refusé.
- **Tests** : `test_the_pool_goes_as_deep_as_the_headline_metric` ; `test_judged_at_20_is_reported` ; `test_unchanged_passages_keep_their_ids_when_a_statement_is_cut_again` ; `test_a_prompt_example_from_a_test_statement_is_refused`.
- **Docs à mettre à jour** : `docs/07-evaluation.md` ; `docs/ops/annotation.md` (volume à annoter) ; ADR-0016 (révision) ; case R13.
- **Durée** : 2,5 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/07-evaluation.md, docs/adr/0014-*.md, docs/adr/0016-*.md and
docs/reviews/2026-12-backend.md (finding M-16).
Goal: S08b's first measure is valid and survives a re-cut.
- application/build_pool.py: pool depth 20 (setting of the command); domain/eval_retrieval.py reports judged@20.
- adapters/db/repositories.py replace_for_statement: a passage whose (text, char_start, char_end) is unchanged
  keeps its id; only the others are replaced; the prev/next chain is rebuilt.
- Prompt examples: refuse an example whose statement appears in the locked test split.
Tests (written first): the four tests of roadmap step R13.
Never modify evals/datasets/*/test.jsonl. Say in the plan how much the annotation volume grows.
```

### R14 · Journaux et identité du client

- **Objectif** : aucune adresse ni hypothèse dans les journaux, et une limite de débit qui tient (constats M-13, M-14).
- **Prérequis** : aucun. Remplace les points correspondants de S16.
- **Tâches** : couper le journal d'accès d'uvicorn dans `make api`, l'image et Compose ; `hide_parameters=True` sur le moteur ; journal d'erreurs d'uvicorn passé par structlog ; empreinte des adresses IPv6 par /64 ; refuser `PAROLES_ENV=prod` sans `PAROLES_FINGERPRINT_SALT` ; documenter `--forwarded-allow-ips` derrière le proxy.
- **Critères d'acceptation** : une insertion qui échoue ne journalise ni l'hypothèse ni l'empreinte ; deux adresses du même /64 partagent leur compteur ; l'application refuse de démarrer en production sans clé d'empreinte.
- **Tests** : `test_a_failing_insert_does_not_log_the_hypothesis` ; `test_ipv6_clients_are_counted_by_their_64` ; `test_ipv4_clients_are_counted_by_their_address` ; `test_prod_refuses_to_start_without_a_fingerprint_salt` ; `test_the_server_commands_disable_the_access_log`.
- **Docs à mettre à jour** : `docs/ops/dev.md` ; `docs/legal/retention.md` (ligne des journaux, par le mainteneur) ; `.env.example` ; S16 (tâches reprises) ; case R14.
- **Durée** : 2,5 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (secrets, logging), docs/legal/retention.md and docs/reviews/2026-12-backend.md (M-13, M-14).
Goal: no personal data in logs, and a client identity that holds.
- uvicorn access log off in make api, backend/Dockerfile and docker-compose.yml; uvicorn's error logger goes
  through structlog and its redaction processor.
- adapters/db/session.py: hide_parameters=True (a SQL error never prints bound values).
- domain/claims.py: an IPv6 address is fingerprinted by its /64, an IPv4 address whole.
- settings.py: env=prod without fingerprint_salt, CORS origins or app database URL refuses to start.
- docs/ops/dev.md: --forwarded-allow-ips behind the reverse proxy (deps.py docstring corrected too).
Tests (written first): the five tests of roadmap step R14. Never log the hypothesis, an address or a fingerprint.
```

### R15 · Purge de rétention et droits étroits

- **Objectif** : les durées de `docs/legal/retention.md` sont appliquées par du code testé, sous un droit minimal (constats M-15, m-02).
- **Prérequis** : aucun. Remplace le point « purge » renvoyé à S16 par S11.
- **Tâches** : commande `paroles ops purge` (empreintes de plus de 30 jours mises à NULL, recherches de plus de 12 mois supprimées avec leur synthèse) ; migration `0016` : retirer `UPDATE` et `DELETE` larges sur `claim_query`, purge par une fonction `SECURITY DEFINER` du propriétaire ; `UPDATE` de `passage` par colonnes ; refuser au démarrage une URL applicative qui n'est pas `paroles_app`.
- **Critères d'acceptation** : la purge tourne sous `paroles_app` sans droit `DELETE` direct ; `UPDATE passage SET text = …` est refusé au rôle applicatif ; l'application refuse de démarrer avec l'URL du propriétaire.
- **Tests** : `test_fingerprints_older_than_30_days_are_erased` ; `test_searches_older_than_12_months_are_deleted_with_their_summary` ; `test_a_recent_search_is_kept` ; `test_the_app_role_cannot_rewrite_a_passage_text` ; `test_the_application_refuses_an_owner_url` ; migration réversible.
- **Docs à mettre à jour** : `docs/legal/retention.md` (état des mécanismes, par le mainteneur) ; `docs/08-legal-checklist.md` ; ADR-0018 (suivi) ; `docs/03-architecture.md` §3.4 ; S16 ; case R15.
- **Durée** : 3 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (two database roles), docs/legal/retention.md, docs/adr/0018-*.md and
docs/reviews/2026-12-backend.md (findings M-15, m-02). Use the schema-reviewer subagent on the migration.
Goal: retention enforced by tested code under a narrow right.
- Migration 0016 (new file, reversible): REVOKE UPDATE, DELETE on claim_query from paroles_app; an owner-owned
  SECURITY DEFINER function purges (fingerprints older than 30 days set to NULL, searches older than 12 months
  deleted, their summaries by cascade); UPDATE on passage granted per column (embedding, embedding_model,
  segmenter_version, spoken_at, start_ms, end_ms).
- paroles ops purge [--dry-run]: calls the function as paroles_app and prints the counts.
- create_engine(privileged=False) refuses a URL whose user is not paroles_app.
Tests (written first, integration): the five tests of roadmap step R15, plus head -> base -> head.
Never edit an applied migration.
```

### R16 · Schéma : clés étrangères et test de dérive

- **Objectif** : le redécoupage d'une intervention ne peut pas échouer sur une clé étrangère, et le test de dérive voit les index partiels (constats m-01, m-03).
- **Prérequis** : aucun. À faire avant S14.
- **Tâches** : migration `0017` : `ON DELETE CASCADE` sur `passage_topic.passage_id` et sur `stance_feedback.stance_judgment_id` ; passer la suppression des passages par la traduction d'erreurs du dépôt ; comparer `pg_get_indexdef` et `pg_get_constraintdef` entre les migrations et les modèles.
- **Critères d'acceptation** : redécouper une intervention dont un passage est étiqueté par un thème réussit ; modifier la clause `WHERE` d'un index partiel dans un modèle fait échouer le test de dérive.
- **Tests** : `test_a_tagged_passage_can_be_cut_again` ; `test_feedback_follows_its_judgment` ; `test_partial_indexes_match_the_models` ; `test_check_constraints_match_the_models` ; migration réversible.
- **Docs à mettre à jour** : `docs/03-architecture.md` §3.4 (cascades) ; case R16.
- **Durée** : 2 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.4 and docs/reviews/2026-12-backend.md (findings m-01, m-03).
Use the schema-reviewer subagent on the migration.
Goal: a schema ready for S14.
- Migration 0017 (new file, reversible): ON DELETE CASCADE on passage_topic.passage_id and on
  stance_feedback.stance_judgment_id (derived data, like stance_judgment since 0013); models updated to match.
- replace_for_statement: the delete goes through the repository's constraint translation (a domain error, never
  a raw IntegrityError).
- tests/integration/test_migrations.py: compare pg_get_indexdef and pg_get_constraintdef between a migrated
  database and one built from the models (the trick the generated-column test already uses).
Tests (written first): the four tests of roadmap step R16, plus head -> base -> head.
```

---

## Phase 3 : interface

### S12 · Frontend : base et page de recherche

- **Objectif** : choisir une personne, saisir une hypothèse, voir les colonnes **« Pour » | « Contre »** côte à côte, plus « Nuancé » en dessous, la **synthèse** et la **conclusion chiffrée** (ADR-0010).
- **Prérequis** : S11.
- **Tâches** : client API généré ; mise en page, accessibilité (RGAA/WCAG AA) ; sélecteur de personne (autocomplétion) ; formulaire de saisie de l'hypothèse ; consommation du SSE ; carte de passage (extrait, span surligné, date, média, niveau de confiance, lien source horodaté, « voir le contexte ») ; bloc conclusion (pourcentage, nombre de passages par colonne, lien vers la formule) ; bloc synthèse (chaque phrase avec ses renvois aux passages) ; bandeau méthodologique permanent ; boutons « Ce classement me semble faux » (son retour a une durée de conservation : la purge doit le supprimer après 12 mois, `docs/legal/retention.md`) et « Signaler ».
- **Critères d'acceptation** : les deux colonnes sont toujours rendues, même vides (« Aucun passage trouvé dans les sources couvertes »), avec la même largeur ; chaque renvoi de la synthèse mène au passage cité ; test E2E Playwright du parcours ; Lighthouse accessibilité ≥ 95.
- **Tests** : composants (colonnes vides, ordre stable, conclusion, renvois de la synthèse), E2E.
- **Durée** : 10 h.
- **Code fait (9 décembre 2026)** (ADR-0023, proposé) :
  - **Décisions validées par le mainteneur** :
    - un retour envoie `{query_id, passage_id, suggested_label, comment?}` ; le serveur retrouve le classement ; aucune donnée du client n'est stockée ; 50 retours au plus par classement ; commentaire de 500 caractères au plus, jamais renvoyé ni journalisé ;
    - le flux est lu par `fetch` et un analyseur écrit à la main, pas par `EventSource` (qui ne lit pas un refus et rouvre le flux tout seul) ;
    - Tailwind seul, liste des personnes écrite à la main (modèle WAI-ARIA) ; shadcn/ui attend une page qui en a besoin ;
    - la page de résultat lit d'abord le résultat stocké et n'ouvre le flux que s'il reste un passage à classer ou si la synthèse manque ;
    - le navigateur appelle l'API directement (`NEXT_PUBLIC_API_URL`) ;
    - « Signaler » mène à une page d'attente jusqu'à S15 ; le lien vers la source n'a pas d'horodatage (comptes rendus écrits seulement) ;
    - le test de bout en bout tourne contre une API de test (`backend/tests/e2e_server.py`), pas contre la pile Docker, dont l'image n'a pas les modèles avant S17 ;
    - axe bloque la CI ; Lighthouse se lance à la main.
  - **Backend** : migration `0020` (purge des retours de plus de 12 mois, index sur `created_at`, `paroles_app` ne peut plus modifier un retour) ; `domain/feedback.py` ; `SendStanceFeedback` ; `POST /v1/stance-feedback` (204 ; 404, 409, 422, 429) ; `PAROLES_FEEDBACK_PER_LABEL_LIMIT`.
  - **Frontend** : `src/lib` (`paroles.ts` : appels typés par le contrat ; `sse.ts` ; `claim-state.ts` : l'état de la page, une fonction pure ; `evidence.ts`, `format.ts`, `context.ts`) ; composants (colonnes, carte de passage, contexte, retour, conclusion, synthèse, bandeau de méthode, liste des personnes, formulaire, résultat) ; pages `/recherche`, `/recherche/[id]`, `/methodologie` (formule de la conclusion), `/signaler` ; tous les textes dans `src/i18n/fr.ts` (règle eslint).
  - **Critères** :
    - colonnes toujours rendues et de même largeur : `stance-columns.test.tsx` et le test Playwright « the two columns have the same width, even when one is empty » ;
    - chaque renvoi mène au passage cité : `summary-block.test.tsx` et « a summary reference leads to the cited passage » ;
    - parcours E2E : 7 tests Playwright, tâche `e2e` de la CI ;
    - Lighthouse accessibilité : 100 sur le formulaire et sur une page de résultat, mobile et bureau (Lighthouse 13.7.0, lancé à la main) ; axe : aucune violation WCAG 2.2 A ou AA.
  - **Suites** :
    - **S13** : ~~`/methodologie` complète et `/parole/[id]` ; la carte de passage y renverra~~ (fait) ;
    - **S15** : formulaire de signalement à la place de `/signaler` (fait) ; limite de retours par compte (reportée à S19, avec les comptes) ;
    - **avant la clé Mistral** : un flux dont tous les passages sont classés mais dont la synthèse a échoué (`invalid`, `error`) redemande la synthèse à chaque ouverture de la page, sans que R07 compte ces ouvertures : borner les nouvelles tentatives ;
    - les bornes de l'hypothèse (3 à 300) et du commentaire (500) sont écrites dans l'API et dans le frontend : les servir par l'API (`/v1/methodology`, qui existe depuis S13 mais ne les sert pas) ou les lire dans le contrat ;
    - ~~**S17** : test de fumée contre la pile Docker quand l'image a les modèles ; proxy et `NEXT_PUBLIC_API_URL` vide~~ fait en S17 (`test_production_stack.py`).

**Prompt Claude Code :**
```
Read CLAUDE.md (UI rules), docs/03-architecture.md §3.5. Use the generated API client only.
Goal: the claim search page in Next.js 16 (App Router, server components by default, Tailwind + shadcn/ui).
- Route /recherche: person combobox (GET /v1/persons?q=), hypothesis textarea, submit -> POST then EventSource stream.
- Layout: two equal columns "Pour" | "Contre", always rendered (empty state text from i18n), "Nuancé" section below.
  Conclusion block (share in %, counts per column, link to the formula on /methodologie) and summary block (each sentence
  with links to the passages it cites), both from the summary/conclusion SSE events.
- PassageCard: excerpt with evidence span highlighted, date, publisher, verification badge, source link with timestamp,
  "Voir le contexte" (expands prev/next + interviewer question), "Ce classement me semble faux", "Signaler".
- Permanent method banner linking /methodologie, showing method_version and transparency stats.
- All strings in src/i18n/fr.ts. Page metadata: robots noindex; title must NOT contain the hypothesis.
Tests (written first): Vitest for empty columns, card, conclusion and summary links; Playwright e2e against the docker stack
with the fake classifier and summary writer.
```

### S13 · Page d'une prise de parole et page méthodologie

- **Objectif** : la traçabilité totale (principe n°4) est visible.
- **Tâches** : `/parole/[id]` : texte, contexte, source, archives (lien Wayback), niveau de vérification expliqué, **historique des versions** (diff), contributeur (robot ou humain), bouton de droit de réponse ; `/methodologie` générée depuis `docs/methodology.md` plus les métriques et versions servies par `/v1/methodology`.
- **Critères d'acceptation** : depuis n'importe quel passage, on remonte en 2 clics au minimum à la source d'origine **et** à l'archive ; l'historique affiche chaque révision avec son motif.
- **Durée** : 6 h.
- **Code fait (9 décembre 2026)** (ADR-0024, proposé) :
  - **Constats au départ** (base de développement : 2 436 prises de parole, 430 sources) : aucune archive (`source_archive` vide, l'archivage Wayback est à S21) ; une seule version par prise de parole, au motif `import by bot:an (an-syceron 6)` ; aucune mesure publiée ; `docs/methodology.md` n'existait pas.
  - **Décisions validées par le mainteneur** :
    - la page montre les copies archivées enregistrées, sinon « Aucune copie archivée pour l'instant » ; pas de lien construit vers la Wayback Machine ;
    - les mesures de qualité ne sont pas servies avant le premier résultat (S08b) ;
    - l'historique est calculé par le serveur : numéro, date, motif tel qu'enregistré, auteur (robot ou personne), différence des champs visibles (texte par mots avec `difflib`, date des propos, niveau de vérification, langue) ; un autre changement est « technique », sans détail ; aucun instantané ni identifiant interne ne sort ;
    - `marked` rend `docs/methodology.md` sur le serveur, à la construction du site ;
    - « Droit de réponse » mène à une page d'attente jusqu'à S15 ;
    - la page d'une prise de parole est un composant client, au titre fixe.
  - **Ajouté après la relecture du schéma** : une version écrite quand la prise de parole n'était pas publique ne dit rien de ce qui a changé (`withheld`, principe n° 4) ; un instantané plus ancien qu'un champ ne montre pas de faux changement.
  - **Backend** : `domain/revisions.py` ; `GetStatementHistory` ; `GET /v1/statements/{id}/revisions` ; `GET /v1/methodology` (méthode en service et son empreinte) ; `contributor_kind` sur la page d'une prise de parole. Aucune migration.
  - **Frontend** : `/parole/[id]` (texte dans sa langue, une ancre par passage, contexte, source, copies archivées, vérification expliquée, contributeur, historique, liens « Droit de réponse » et « Signaler ») ; la carte de passage y mène ; `/methodologie` (document et encadré « Méthode en service ») ; `/droit-de-reponse` (page d'attente) ; `docs/methodology.md`, première version.
  - **Critères** :
    - source et archive en deux clics : `passage-card.test.tsx`, `statement-view.test.tsx` et le test Playwright « from a passage, the source and the archive are two clicks away », **sur une source fictive archivée** ; sur les données réelles, la source seulement, jusqu'à S21 ;
    - chaque révision avec son motif : `test_api_statement_history.py`, `revision-history.test.tsx` et « the history shows each version with its reason and what changed ».
  - **Suites** :
    - **S08b** : mesures publiées dans `/v1/methodology` et dans le document ;
    - **S15** : formulaires de signalement et de droit de réponse (faits) ; caviardage d'une version (non fait : le retrait légal est une visibilité, ADR-0027) ;
    - **S18** : `docs/methodology.md` finalisée (le texte actuel est à relire par le mainteneur) ;
    - **S21** : archives réelles, puis revoir le critère de S13 sur de vraies sources ;
    - **V2, avant les comptes** : une seule règle pour montrer ou non un pseudonyme (profil non public, compte supprimé) ; les motifs de correction sont publics ;
    - `make up-full` : sur le poste du mainteneur, l'API en conteneur est refusée par la base (`paroles_app`, mot de passe `POSTGRES_APP_PASSWORD` de `.env`) ; l'image `web` seule a été vérifiée.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/03-architecture.md §3.4.9.
Goal: traceability pages.
- /parole/[id]: statement text, context, source metadata, archive links, verification level with plain-French explanation,
  contributor (bot or user handle), revisions timeline with text diff and reason, buttons "Droit de réponse" and "Signaler".
- /methodologie: render docs/methodology.md (MDX or remark) + live data from GET /v1/methodology (model/prompt versions, published metrics, date).
Backend: add GET /v1/methodology if missing. E2E test: from a search result, reach source + archive in ≤2 clicks.
```

### S14 · Thèmes et page profil

- **Objectif** : profil = identité, thèmes, frise chronologique.
- **Tâches** : `topics.yaml` (~25 thèmes, définitions relues) ; `TopicAssigner` (similarité aux centroïdes + arbitrage LLM, étiquette uniquement) ; évaluation sur 200 passages annotés (F1 micro) ; notebook BERTopic d'exploration ; page `/personne/[id]` : affiliations datées (Wikidata), thèmes (nombre de passages), frise filtrable par thème et par période, lien « Interroger cette personne sur une hypothèse ».
- **Critères d'acceptation** : F1 micro des thèmes ≥ 0,75 sur l'échantillon annoté ; temps de rendu serveur < 1 s.
- **Plan révisé (7 décembre 2026)** : l'échantillon de 200 passages (distinct du jeu de S08) est annoté avec S08b ; le F1 est mesuré à ce moment-là.
- **Durée** : 12 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.6.
Goal: topics + profile page.
- data/registry/topics.yaml schema (slug, label_fr, definition_fr, examples[]), loader + validation; I will write the content.
- ports/topics.py TopicAssigner; adapter: cosine similarity between passage embedding and topic centroids (definition + examples),
  multi-label with threshold; LLM arbitration only for passages within a margin (label output only). Nightly incremental task.
- `paroles eval topics` on evals/datasets/topics_v1 (I annotate 200 passages): micro/macro F1.
- notebooks/bertopic_exploration.ipynb (BERTopic on a sample) — exploration only, not imported by src.
- /personne/[id]: Wikidata identity + dated affiliations, topics with passage counts, timeline (cursor-paginated, filters topic/date/source kind),
  CTA to search with this person preselected.
```

---

## Phase 4 : mise en ligne du MVP

Pas de mise en ligne publique avant que S08b soit faite et que les mesures de S09, S10 et S14 soient publiées (plan révisé du 7 décembre 2026).

Recentrage du 15 décembre 2026 (ADR-0030) : S17b et S18 viennent après S32 à S36 et S08b. Le produit se teste d'abord en
local.

### S15 · Signalements, droit de réponse et pages légales (minimum avant la mise en ligne)

- **Tâches** : formulaire de notification DSA (catégories, explication motivée, nom et e-mail si requis, déclaration de bonne foi) ; accusé de réception par e-mail ; file d'administration ; `moderation_action` avec exposé des motifs ; masquage conservatoire en un clic ; formulaire de droit de réponse ; pages Mentions légales, Confidentialité, CGU, Point de contact (DSA), Méthodologie ; journal d'audit.
- **Critères d'acceptation** : un signalement crée `report` + accusé de réception + entrée d'audit ; une action de modération exige un motif ; le contenu masqué disparaît de la recherche immédiatement (test).
- **Durée** : 5 h. **Faire relire les textes par un juriste** (voir `08-legal-checklist.md`).
- **Code fait (10 décembre 2026)** (ADR-0027, proposé) :
  - **Constats au départ** : les tables `report`, `moderation_action` et `right_of_reply` existaient depuis la migration `0001`, vides ; aucun compte de modération, aucun envoi d'e-mail, aucun chiffrement ; `/signaler` et `/droit-de-reponse` étaient des pages d'attente.
  - **Décisions validées par le mainteneur** (9 décembre 2026) :
    - la file d'administration est en ligne de commande (`paroles moderation …`) ; pas de route `/admin` avant les comptes (S19) ;
    - trois actions : `hide`, `restore`, `remove_legal` ; `relabel` et `correct_attribution` sont refusées (S25) ;
    - nouvelle dépendance `cryptography` (Fernet) : l'adresse e-mail de l'auteur d'une demande est chiffrée au repos, clé `PAROLES_PII_KEY` ;
    - nom et adresse exigés pour les six catégories de contenu illicite, facultatifs pour les quatre autres ; déclaration de bonne foi toujours exigée ;
    - le retrait pour raison légale est une visibilité (`removed_legal`), sans effacement ; un import ne lève jamais une décision de modération ;
    - la purge est construite avec des durées non validées : empreintes 30 jours, signalements clos 3 ans après leur décision, décisions conservées.
  - **Backend** : `domain/moderation.py` (règles d'un signalement, d'une décision, d'une demande de réponse) ; ports `Mailer` et `PiiCipher`, adaptateurs `adapters/mail/` (console, SMTP) et `adapters/crypto.py` ; `POST /v1/reports` et `POST /v1/replies` (201 avec une référence, accusé de réception par e-mail, limite de 5 par heure et par client) ; `replies` dans `GET /v1/statements/{id}` ; commandes `paroles moderation queue | show | hide | restore | remove-legal | reject | acknowledge-pending | reply show | verify | publish | refuse` et `paroles admin add-moderator` ; migrations `0022` à `0026` ; purge étendue.
  - **Frontend** : formulaires `/signaler` et `/droit-de-reponse` ; réponse publiée sous son propre titre sur la page d'une prise de parole ; `/mentions-legales`, `/confidentialite`, `/cgu`, `/contact-dsa` rendues depuis `docs/legal/pages/*.md` (projets de texte ; éditeur lu dans `SITE_*` à la construction) ; pied de page sur toutes les pages.
  - **Critères** :
    - un signalement crée `report`, un accusé de réception et une entrée d'audit : `test_api_reports.py::test_a_report_creates_the_report_its_acknowledgment_and_an_audit_entry` ;
    - une action de modération exige ses motifs : `test_moderation.py::test_a_moderation_action_needs_its_facts_and_its_ground`, `test_migrations.py::test_a_report_or_an_action_without_its_required_text_is_refused_by_the_database`, `test_cli_moderation.py::test_hide_is_one_command_and_refuses_to_run_without_reasons` ;
    - le contenu masqué quitte la recherche immédiatement : `test_moderation.py::test_a_hidden_statement_leaves_the_search_at_once` (même transaction ; recherche hybride, recherche incluant les non vérifiables, page, historique, chronologie).
  - **Trouvé en chemin et corrigé** : un nouvel import rendait publique une prise de parole masquée dont l'entrée avait changé ; les mots d'une prise de parole retirée pouvaient revenir sous un autre identifiant d'enregistrement ; une erreur 422 nommait un champ inconnu envoyé par le client ; un message de configuration refusée affichait la fin de la dernière valeur lue, qui pouvait être la clé de chiffrement ; ce qu'écrit l'auteur d'une demande pouvait imiter des lignes de `show` (nom avec saut de ligne ou écrit comme une adresse, retour chariot dans le texte) ; une réponse pouvait être publiée sur une prise de parole masquée ou retirée ; après un envoi, les formulaires gardaient leur état pour un autre contenu de la même visite (`cacheComponents`), et le formulaire de recherche restait « en cours » au retour.
  - **Relecture** : `schema-reviewer` (aucun point bloquant) et quatre relectures (sécurité et données personnelles, backend, frontend, tests) ; aucun point bloquant ; les points retenus sont corrigés, les autres sont dans les suites.
  - **Non fait, par décision** : envoi de la décision à l'auteur du signalement ; notification au contributeur ; caviardage des instantanés (le texte d'une prise de parole retirée reste en base) ; limite de retours par compte (S19) ; `docs/legal/droits.md`.
  - **Suites** :
    - **juriste** : textes des quatre pages légales ; durées de conservation, dont les 3 ans des demandes de droit de réponse closes (fixés par le mainteneur) ; le retrait par la visibilité suffit-il ; nom de l'auteur en clair ;
    - **mainteneur** (décidé le 2026-12-10) : l'historique public signe une décision « la modération », sans pseudonyme ; l'alerte J+2 reste jusqu'à la publication ou au refus ; les durées de conservation ne sont données que par `/confidentialite` ; les demandes de droit de réponse closes sont supprimées 3 ans après leur décision ;
    - **S16** : ~~borner la taille du corps des requêtes au proxy (un corps refusé n'est pas compté par la limite)~~ (fait en S16, dans l'API et au proxy) ;
    - **S17** : ~~`PAROLES_PII_KEY`, les réglages d'e-mail et `PAROLES_PUBLIC_SITE_URL` dans `docker-compose.yml` et en production~~ ; envoi SMTP réel à vérifier à la main (S17b) ; ~~`acknowledge-pending` et la purge planifiés~~ (fait en S17) ;
    - **migration de durcissement** (une seule, plus tard) : `CHECK` « clos si et seulement si `decided_at` est renseigné » sur `report` (sinon un signalement clos sans date ne serait jamais purgé ; aucun code n'en écrit) ; `decided_by` obligatoire tant qu'aucune décision n'est automatisée ;
    - **plus tard** : ~~rotation de la clé de chiffrement (une seule clé aujourd'hui : après un changement, les adresses déjà enregistrées ne se lisent plus)~~ (fait en S16, `paroles ops rotate-pii-key`) ; abandon d'un accusé de réception qui ne partira jamais (`acknowledge-pending` le retente et sort en erreur à chaque passage) ; clôture de plusieurs signalements du même contenu par une seule décision ; rattrapage de l'accusé de réception d'une demande de réponse ; délai de grâce contre un accusé envoyé deux fois ; routes d'administration avec les comptes (S19).

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/08-legal-checklist.md (items marked MVP).
Goal: notice-and-action, moderation log, right of reply, legal pages.
- POST /v1/reports with DSA art.16-style fields; acknowledgment email (SMTP via settings; console backend in dev).
- Admin queue: list/filter reports, actions hide/restore/relabel/correct_attribution/remove_legal, each REQUIRING a statement of reasons
  (facts, ground), writing moderation_action + audit_event; hidden content leaves search instantly (is_searchable trigger in the repository).
- POST /v1/replies + admin handling; published replies are shown next to the targeted statement.
- Frontend pages (placeholders with TODO for lawyer review): /mentions-legales, /confidentialite, /cgu, /contact-dsa, /signaler.
Tests: report lifecycle, moderation requires reasons, hidden statement not returned by hybrid search.
```

### S16 · Observabilité, maîtrise des coûts et sécurité

- **Tâches** : structlog JSON + identifiant de corrélation ; GlitchTip/Sentry ; Langfuse ; `/metrics` ; tableau de bord des coûts (requête SQL sur les coûts journalisés) ; alertes e-mail sur le budget à 80 % ; en-têtes de sécurité (CSP, HSTS via Caddy) ; CORS strict ; dépendances auditées ; utilisateur non root dans les images.
- **Fait en R14** : journaux structlog sans adresse ni hypothèse (journal d'accès coupé, erreurs d'uvicorn par structlog, paramètres et `DETAIL` des erreurs SQL masqués), production refusée sans clé d'empreinte, origines CORS ni rôle restreint. Reste ici : l'adresse du proxy dans `--forwarded-allow-ips` (fait en S17).
- **Fait en R15** : la purge de rétention (`paroles ops purge`, fonction du propriétaire, migration 0018) et les droits étroits du rôle applicatif sur `claim_query` et `passage`. Reste ici : la lancer chaque jour en production (fait en S17 : `deploy/daily.sh`).
- **Repris de S10** (ADR-0017) : Langfuse, reporté de S10 (l'ancienne API d'ingestion de Langfuse Cloud est refusée depuis le 16 novembre 2026 : passer par l'API actuelle, et justifier toute dépendance) ; le journal des coûts existe déjà (table `llm_usage`, une ligne par appel payé) : le tableau de bord et l'alerte à 80 % le lisent.
- **Critères d'acceptation** : une erreur volontaire apparaît dans GlitchTip avec l'identifiant de requête ; le budget LLM simulé à 80 % déclenche l'alerte ; Mozilla Observatory ≥ B+.
- **Durée** : 4 h.
- **Code fait (10 décembre 2026)** (ADR-0028, proposé) :
  - **Constats au départ** : les journaux structlog portaient déjà l'identifiant de requête et masquaient les secrets (R14) ; `llm_usage` gardait déjà le coût de chaque appel ; aucune erreur ne quittait les journaux, aucun appel au modèle n'était tracé, aucun en-tête de sécurité n'était posé, ni par l'API ni par le site ; il n'y a pas de `worker` : rien à propager vers lui.
  - **Décisions validées par le mainteneur** (10 décembre 2026) :
    - Langfuse ne reçoit aucun texte : modèle, version du prompt, jetons, durée, issue, coût, identifiant de requête ;
    - deux nouvelles dépendances : `sentry-sdk` (erreurs vers GlitchTip) et `prometheus-client` (`/metrics`) ;
    - les applications posent la politique de contenu et les autres en-têtes ; Caddy n'ajoute que HSTS et la limite du corps ;
    - la rotation de `PAROLES_PII_KEY` et le plafond de recherches simultanées par client sont faits ici.
  - **Backend** :
    - erreurs : `adapters/observability/errors.py` (`sentry-sdk` en simple client, aucune collecte, liste blanche des champs envoyés) ; l'intergiciel signale toute erreur non prévue avec l'identifiant de requête ; `PAROLES_SENTRY_DSN` ;
    - traces : port `LlmTracer`, `adapters/observability/langfuse.py` (OTLP/HTTP par `httpx`, hors du chemin de la requête, sans texte) ; les trois clients Mistral tracent chaque appel, réussi ou non ; l'API branche le traceur pour la position et la synthèse ;
    - coûts : `paroles ops costs [--month]` et `paroles ops budget-alert` (`application/budget_alert.py` : un e-mail à partir de 80 % du budget du mois, une fois par mois, inscrit au journal d'audit) ; `PAROLES_ALERT_EMAIL`, exigée en production ;
    - mesures : `GET /metrics` (Prometheus), fermée sans `PAROLES_METRICS_TOKEN`, hors du contrat OpenAPI ;
    - sécurité : en-têtes sur chaque réponse, documentation interactive coupée en production, CORS réduit (méthodes, en-têtes, origines https en production), corps limité à 128 Kio (`PAROLES_MAX_BODY_BYTES`), deux flux ouverts au plus par client (`PAROLES_CLAIM_CONCURRENT_STREAMS`) ;
    - clé des adresses : `PAROLES_PII_OLD_KEYS` et `paroles ops rotate-pii-key [--dry-run]`.
    - Aucune migration.
  - **Frontend** : `src/lib/security-headers.ts` et `next.config.ts` : politique de contenu statique (le site et l'API seulement ; scripts en ligne permis, `cacheComponents` interdisant les nonces), `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Cross-Origin-Opener-Policy`, `Permissions-Policy`.
  - **Déploiement et CI** : `deploy/security.caddy` (HSTS deux ans, limite du corps, pas de `/metrics` public), essayé dans un vrai Caddy ; tâche `audit` de la CI et `make audit` (`uv audit`, `pnpm audit --prod`), non bloquants ; un test refuse une image qui tournerait en root.
  - **Critères** :
    - une erreur volontaire part avec l'identifiant de requête : `test_error_tracking.py::test_an_unhandled_error_is_reported_with_its_request_id` (ce que le service recevrait, lu sur un transport de test) et `test_a_reported_error_holds_nothing_of_the_request_or_its_sender` ; ⚠️ **l'affichage dans un vrai GlitchTip reste à vérifier à la main** (aucune instance avant S17) ;
    - un budget à 80 % déclenche l'alerte : `test_llm_costs.py::test_a_budget_spent_at_80_percent_sends_one_alert`, `test_the_alert_is_sent_once_a_month`, `test_under_80_percent_nothing_is_sent`, `test_ops_budget_alert_mails_the_operator_and_says_what_it_did` (vraie base, e-mail lu sur un faux serveur) ;
    - ⚠️ **Mozilla Observatory ≥ B+ : non mesuré** (il faut un site en https sur un nom public, S17). Les en-têtes qu'il note sont testés : `test_api.py::test_every_answer_forbids_sniffing_and_framing`, `frontend/tests/e2e/security-headers.spec.ts` (site construit ; aucune page ne viole sa politique), `test_deploy.py::test_the_proxy_tells_browsers_to_come_back_in_https_for_two_years`.
  - **Relecture** : `schema-reviewer`, aucun point bloquant. Corrigé : l'essai à blanc de la rotation verrouillait les lignes qu'il ne faisait que lire (`test_rotate_pii_key.py::test_a_dry_run_does_not_wait_for_a_decision_in_progress`). Dans les suites : deux passages simultanés de `budget-alert` peuvent envoyer deux e-mails.
  - **Non fait, par décision ou faute de moyen** : traces Langfuse des commandes (`paroles eval`, `topics assign --arbitrate` ; leur coût est dans `llm_usage`) ; rotation des journaux (faite en S17) ; audits bloquants ; propagation de l'identifiant vers un `worker` (il n'existe pas).
  - **Suites** :
    - **S17** : installer GlitchTip et y vérifier une erreur volontaire et la recherche par `request_id` ; créer le projet Langfuse UE et vérifier l'authentification OTLP et les jetons affichés (⚠️ tirés de la documentation, jamais essayés sur un compte) ; mesurer Mozilla Observatory ; importer `deploy/security.caddy` dans le Caddyfile ; `--forwarded-allow-ips` ; lancer chaque jour `ops budget-alert` et `ops purge` ; réglages `PAROLES_SENTRY_DSN`, `PAROLES_LANGFUSE_*`, `PAROLES_METRICS_TOKEN`, `PAROLES_ALERT_EMAIL` en production ; rotation des journaux ; — en S17 : `security.caddy` importé, `--forwarded-allow-ips`, `ops budget-alert` et `ops purge` chaque jour, réglages dans `deploy/env.example` et rotation des journaux faits ; le reste passe à S17b.
    - **juriste** : `/confidentialite` ne nomme aucun sous-traitant ; Langfuse (cloud UE) reçoit des données techniques sans texte ni adresse, GlitchTip sera hébergé dans l'UE (décision S17) : faut-il les citer ;
    - **avant la mise en ligne publique** : rendre les audits de dépendances bloquants ;
    - **plus tard** : retirer `'unsafe-inline'` de `script-src` quand Next saura signer les scripts des pages rendues à la construction ; un verrou consultatif contre un double envoi de l'alerte ; compteur des flux ouverts partagé si l'API tourne en plusieurs processus ; index sur `audit_event (action, created_at)` si la table grossit.

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/02-tech-study.md §2.11.
Goal: production-grade observability and guards.
- structlog JSON with request_id/correlation_id propagated api->worker; secret-redaction processor with a unit test.
- Sentry SDK pointed at GlitchTip via SENTRY_DSN (no-op if unset); Langfuse tracing for every LLM/ASR call (no-op if unset).
- Cost ledger table or reuse of existing cost fields + `paroles ops costs --month` + alert email at 80% of LLM_MONTHLY_BUDGET_EUR.
- Security headers (Caddyfile snippet in deploy/), strict CORS, non-root Docker users, pip-audit/pnpm audit in CI (non-blocking).
```

### S17 · Déploiement et démarrage local en une commande

- **Tâches** : Dockerfiles multi-étapes ; `docker-compose.prod.yml` + Caddyfile ; service `migrate` ; sauvegardes `pg_dump` chiffrées (age) vers le stockage objet, avec rotation et **test de restauration** ; `deploy.yml` ; **`make demo`** : télécharge le dump de démo (3 personnes, vecteurs précalculés) depuis une release GitHub et lance tout, sans clé API (sans classifieur : les passages trouvés, non classés ; le NLI reste réservé à l'évaluation, ADR-0017).
- **Critères d'acceptation** : sur une machine vierge, `git clone && make demo` mène à une recherche fonctionnelle en moins de 10 min ; un tag `v0.1.0` déploie sur le VPS ; la restauration d'une sauvegarde est testée et documentée (`docs/ops/restore.md`).
- **Durée** : 6 h.
- **S17a, code fait (15 décembre 2026)** (ADR-0029, proposé). S17b, le serveur lui-même, se fait avec le mainteneur.
  - **Reporté (ADR-0030)** : S17b attend un produit qui marche en local (S32 à S36) et S08b. Depuis S32, `make demo`
    classe les passages avec le NLI (ses poids sont dans l'image) ; Langfuse ne sert qu'avec la couche LLM.
  - **Décisions validées par le mainteneur** : GlitchTip hébergé dans l'UE (pas auto-hébergé) ; l'image de l'API publique
    sur GHCR, le site construit sur le serveur avec les `SITE_*` de son `.env`.
  - **Serveur** : `docker-compose.prod.yml` (`db` sur un réseau interne, `migrate` une fois, `api`, `web`, `caddy` à
    adresse fixe, seule de confiance pour `--forwarded-allow-ips` ; `ops` et `backup` sous le profil `ops`) ;
    `deploy/Caddyfile` (TLS, mot de passe de préproduction sauf `/healthz`, journal sans adresse ni requête) ;
    `deploy/env.example` ; images épinglées à la version ; l'image de l'API a l'extra `ml` et les poids des modèles
    (aucun accès à Hugging Face) ; journald gardé 89 jours (`deploy/journald.conf`).
  - **Sauvegardes** : `deploy/backup/` (image `pg_dump`, `age`, `rclone`) ; `backup.sh` : sauvegarde chiffrée publiée
    entière ou pas du tout, rotation 7 jours + 4 semaines (21 jours au plus), `restore` en entier ou pas du tout,
    `demo-dump` ; chaque décision de modération laisse une ligne `moderation_decided` pour être refaite après une
    restauration (`docs/ops/restore.md`).
  - **Tâches du jour** : `deploy/daily.sh` et le minuteur `deploy/systemd/paroles-daily.*` (03 h 30 UTC, rattrapé
    après un arrêt) : purge, accusés de réception en attente, sauvegarde, alerte de budget ; une étape en échec écrit
    au mainteneur (`paroles ops job-failed`).
  - **Déploiement** : `.github/workflows/deploy.yml` (tag `v*` : `ci.yml`, puis `pytest -m stack`, puis l'image testée
    poussée sur GHCR, puis SSH vers une commande forcée) ; `deploy/remote-deploy.sh` (sauvegarde avant une migration,
    `/healthz` à travers Caddy, retour à la release précédente si rien n'a migré, jamais l'ancien code sur un schéma
    plus récent) (`docs/ops/deploy.md`).
  - **Démo** : `make demo` / `make demo-down`, `scripts/demo.sh`, `docker-compose.demo.yml` (projet `paroles-demo`,
    ports sur `127.0.0.1`, aucune clé) ; dump vérifié par sa somme et sa liste de tables, restauré une fois ;
    `demo-dump` refuse une base avec des données non publiques ou le compte d'une personne (`docs/ops/demo.md`).
  - **Critères** :
    - la restauration est testée et documentée : `test_backup_restore.py` (schéma, droits, lignes et recherche
      identiques ; clé fausse, fichier coupé, base non vide), `test_production_stack.py` (le serveur entier démarre sur
      une base restaurée et répond à une recherche à travers le proxy), `docs/ops/restore.md` ;
    - ⚠️ **un tag `v0.1.0` déploie sur le VPS : non vérifié**, faute de serveur (S17b). Testés sans serveur :
      `test_deploy_workflow.py` (l'ordre des tâches, les droits, l'empreinte du serveur) et `test_remote_deploy.py`
      (vrai dépôt git, `docker` et `curl` simulés : premier déploiement, échec avant migration ramené, échec après
      migration arrêté, sauvegarde ratée, commande refusée) ;
    - ⚠️ **`make demo` en moins de 10 minutes : non mesuré** : aucune release ni aucun dump publiés. Testés :
      `test_demo_script.py` et les deux tests `demo_dump` de `test_backup_restore.py`.
  - **Écarts au prompt** : pas de `worker` (Procrastinate n'est pas installé : minuteur systemd, ADR-0029) ; Caddy
    envoie `/v1/*` et `/healthz` à l'API (pas de préfixe `/api`) ; pas de `PAROLES_STANCE_ENGINE=nli` dans la démo ;
    la restauration est une sous-commande de `backup.sh`, pas un `scripts/restore.sh` ; la tâche de CI qui restaure le
    dernier dump de démo publié attend ce dump (le test de pile restaure une sauvegarde fictive) ; `ci.yml` et
    `stack.yml` tournent sur les branches, `deploy.yml` les relance sur un tag.
  - **S17b, avec le mainteneur** : commander le VPS (UE, 8 Go) et le domaine ; stockage objet UE et `rclone.conf` ;
    paire `age` ; SMTP (envoi réel à vérifier à la main) ; `.env` du serveur ; compte `paroles`, journald, minuteur,
    clé de déploiement et secrets de l'environnement `staging` ; GlitchTip (UE) : y voir une erreur volontaire avec
    son `request_id` ; projet Langfuse UE : vérifier l'authentification OTLP et les jetons ; premier tag `v0.1.0` ;
    rendre public le paquet `paroles-api` ; Mozilla Observatory ≥ B+ ; latence de la recherche sur le processeur du
    VPS (avec et sans clé Mistral) ; premier exercice de restauration ; premier dump de démo et chronométrage de
    `make demo` ; vérifier les licences des poids de modèles redistribués dans l'image publique ; le service `worker`
    de S21 dans `docker-compose.prod.yml` (registre en lecture seule, volume des copies de pages, monté aussi dans le
    service `ops` pour la purge) ; l'archivage Wayback (ADR-0034 point 18, reporté de S21 le 2026-12-18).
  - **Suites** : une ligne de journal à la réception d'un signalement ou d'une demande de réponse (sa seule référence),
    pour savoir lesquels redemander après une restauration ; la tâche de CI qui restaure le dump de démo publié ;
    avant un site public : le suivi en direct d'une contribution relit l'API toutes les 2 s (ADR-0035), assez en
    local mais à revoir pour beaucoup de lecteurs, et une limite des contributions par client, en plus de celle par
    compte (ADR-0034).

**Prompt Claude Code :**
```
Read CLAUDE.md and docs/02-tech-study.md §2.11 and docs/04-quality.md §4.5.
Goal: deployment + one-command local demo.
- Multi-stage Dockerfiles for api, worker (with ml extra, CPU torch wheels), web (Next standalone); non-root; healthchecks.
- docker-compose.prod.yml + deploy/Caddyfile (TLS, security headers, /api reverse proxy), migrate one-shot service.
- Backups: nightly pg_dump | age-encrypt | upload to S3-compatible bucket, 7 daily + 4 weekly retention; scripts/restore.sh and docs/ops/restore.md;
  a CI job that restores the latest demo dump into a fresh container and runs smoke queries.
- .github/workflows/deploy.yml on tags v*: build+push to GHCR, SSH deploy, run migrate, check /healthz, rollback on failure.
- `make demo`: fetch demo dump from GitHub release assets, start stack with PAROLES_STANCE_ENGINE=nli (or replay cassettes), print URL.
```

### S18 · Publication des évaluations et README « portfolio »

- **Prérequis** : S32 à S36 (ADR-0030), S08b (annotation) et les mesures reportées de S09, S10 et S14.
- **Tâches** : `README.md` (problème, principes, démo GIF, architecture, résultats chiffrés, limites connues) ; `docs/methodology.md` finalisée ; `LEADERBOARD.md` ; billet technique (optionnel) ; analyse des erreurs publiée ; licences en place.
- **Critères d'acceptation** : un lecteur externe comprend en 2 minutes ce que fait la plateforme, ce qu'elle ne fait pas, et à quel point elle se trompe.
- **Durée** : 4 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/07-evaluation.md, evals/results/LEADERBOARD.md.
Goal: publication-quality README.md (French, with an English summary) and docs/methodology.md.
Include: problem, non-negotiable principles, what the platform does NOT do, architecture diagram (mermaid), data sources and licenses,
evaluation results with CIs and error analysis, known limitations and biases (coverage imbalance, ASR errors, LLM drift), how to run (make demo),
how to contribute (V2 roadmap), licenses. Keep claims strictly supported by results files.
```

---

## Recentrage : un produit sans LLM, testé en local (ADR-0030)

Décision du mainteneur du 15 décembre 2026 : un produit qui marche sur le Mac, sans LLM ni service payant, avant
l'hébergement (S17b) et avant la couche LLM. Ces étapes viennent avant S08b : l'annotation fige les passages, et elle doit
porter sur la base agrandie et sur le classifieur de production.

### S32 · Recherche sans LLM : position par NLI local, synthèse éteinte

- **Objectif** : sans aucune clé, une recherche (une phrase et une personne) rend les colonnes « Pour » et « Contre »,
  les passages nuancés et la conclusion chiffrée, avec une position donnée par le modèle NLI local. Aucun appel réseau.
- **Prérequis** : S11, S17a ; `uv sync --all-groups --extra ml` (torch et transformers).
- **Tâches** :
  - un réglage du moteur de position (par exemple `PAROLES_STANCE_ENGINE = nli | mistral | none`, `nli` par défaut) lu
    par `asgi.py::claim_models` ; le classifieur NLI (`adapters/ml/nli_stance.py`) branché derrière le port
    `StanceClassifier` existant, sans `llm_usage` (rien n'est payé) ni budget ; jugements en cache dans `stance_judgment`
    (`engine = nli`, `engine_version` = révision épinglée, `prompt_version` = empreinte des seuils) ;
  - la synthèse éteinte par défaut (réglage explicite pour la rallumer avec la couche LLM) ; raison affichée existante
    (`unavailable`) ou nouvelle raison, à décider au plan (un changement d'API passe par `make gen-api`) ;
  - le modèle chargé une fois par processus, appelé hors de la boucle d'événements, par lots ; `method_version` et
    `/v1/methodology` disent `nli` et sa révision ;
  - les poids NLI dans l'image (`paroles index warm-up`) et dans `make demo` ;
  - les textes publics : `docs/methodology.md` (comment le NLI range les passages, ce qu'il ne sait pas faire : contexte non
    lu, pas de `nuanced` sur les cas de contrôle), `docs/legal/pages/confidentialite.md` (Mistral n'est plus un
    sous-traitant du MVP), le site sans bloc de synthèse quand il n'y en a pas ;
  - la docstring de `nli_stance.py` (« evaluation only ») et ADR-0017 alignés sur ADR-0030 ;
  - mesurer la latence du classement de 20 passages sur le Mac.
- **Fichiers** : `asgi.py`, `settings.py`, `adapters/ml/nli_stance.py`, `application/search_claim.py`,
  `api/methodology.py`, `backend/Dockerfile`, `docs/methodology.md`, `docs/legal/pages/confidentialite.md`,
  `frontend/src/…` (synthèse absente), `.env.example`.
- **Critères d'acceptation** :
  - sans clé Mistral, `make api` puis `make web` : une recherche réelle remplit « Pour », « Contre » ou « Nuancé », et
    la conclusion est calculée ;
  - chaque jugement stocké porte `engine = nli` et la révision épinglée ; une seconde recherche identique ne reclasse rien ;
  - aucun appel réseau sortant pendant une recherche (test) ;
  - la latence du classement de 20 passages sur le Mac est mesurée et notée ici (cibles de S11 : premier résultat en 4 s,
    tout en 15 s) ;
  - la page méthodologie et la page de confidentialité décrivent ce que fait le site.
- **Tests** : choix du moteur par réglage (unitaire) ; recherche de bout en bout avec un faux NLI (intégration) ; pas de
  `llm_usage` pour un jugement NLI ; synthèse absente par défaut ; e2e : une recherche sans synthèse ; test `ml` local
  avec le vrai modèle.
- **Risques** : qualité inconnue (S08b) ; latence sur processeur ; licence des données d'entraînement (checklist
  juridique, point 24) ; aucun `nuanced` rendu.
- **Durée** : 6 h.

- **Résultat (2026-12-16)** :
  - réglages `PAROLES_STANCE_ENGINE` (`nli` par défaut, `mistral`, `none`) et `PAROLES_SUMMARY_ENGINE` (`none` par
    défaut, `mistral`) ; une clé Mistral seule n'allume plus rien (avant S32, une clé laissée dans `.env` envoyait
    chaque recherche à Mistral) ; un moteur `mistral` sans clé arrête l'API au démarrage ;
  - le modèle NLI lit une paire à la fois (son tokenizer n'est pas sûr entre threads) ; ni budget ni ligne
    `llm_usage` ; jugements stockés avec `engine = nli` et la révision épinglée ;
  - **sortie réseau** : transformers interroge le Hub de Hugging Face à chaque chargement d'un modèle, même à une
    révision épinglée en cache (26 tentatives vers huggingface.co au chargement des deux modèles) ; `make api` tourne
    donc avec `HF_HUB_OFFLINE=1`, comme l'image, et `make models` télécharge les poids une fois
    (`tests/ml/test_search_offline.py`, `tests/integration/test_api_claims_local.py`) ;
  - **latence sur le Mac (Apple M5, processeur)** : chargement du modèle 1,7 s une fois par processus ; 20 passages
    de 156 à 209 mots classés en 2,25 s, le premier lot de 5 en 0,55 s (`mps` : 1,85 s et 0,44 s). Recherche réelle
    par `make api` sur la base de dev : à froid, premier passage en 3,8 s et tout en 5,5 s (chargement des deux
    modèles compris) ; à chaud, 0,66 s et 2,1 s ; la même recherche relancée : 0,12 s, rien n'est reclassé. Cibles
    de S11 (4 s et 15 s) tenues ; R08 ne se rouvre pas ;
  - **qualité, à mesurer à S08b** : sur les 32 cas de contrôle (`tests/fixtures/stance/smoke.jsonl`), F1 macro
    0,489 [0,383 ; 0,580], aucune inversion critique, aucun `nuanced` rendu, et des passages qui prennent position
    rangés « hors sujet » (son erreur la plus fréquente). Sur la base de dev, une recherche a rangé 18 passages sur 20
    « hors sujet » ; une autre a conclu sur 12 passages « contre » dont plusieurs semblent mal lus. R28 se confirme :
    S08b décidera des seuils (réglés sur dev) ou d'un autre modèle ;
  - **mémoire** : l'API de l'image occupe 3,6 Go après une recherche (2,9 Go avant S32) ; son plafond passe de 4 à
    5 Go (`docker-compose.prod.yml`), un serveur de 8 Go reste possible mais serré (`docs/ops/deploy.md`, à trancher
    à S17b) ;
  - restent hors du code : la licence des données d'entraînement (checklist juridique, point 24).

**Prompt Claude Code :**
```
Read CLAUDE.md, ADR-0030, ADR-0017, docs/03-architecture.md §3.5 (claims), backend/src/paroles/asgi.py,
adapters/ml/nli_stance.py and application/search_claim.py.
Goal: a search without any key and without any network call classifies the passages with the local NLI model.
1) A setting picks the stance engine (nli by default, mistral, none). claim_models builds the NLI classifier behind the
   existing StanceClassifier port: no llm_usage row, no budget, judgments cached in stance_judgment with engine "nli",
   the pinned revision and a version of the thresholds. The model loads once per process and runs off the event loop.
2) The summary is off unless a setting turns it on; the stream says why there is none. Any API change goes through
   make gen-api.
3) method_version and /v1/methodology name the NLI engine; the image and make demo bundle its weights (index warm-up).
4) Update docs/methodology.md, docs/legal/pages/confidentialite.md, the nli_stance docstring and the frontend (no summary
   block when there is none).
Tests first: engine choice, end-to-end search with a fake NLI, no outbound call, no summary by default, e2e page.
Measure the latency of 20 passages on my Mac with the real model and write it in docs/05-roadmap.md.
```

### S33 · Saisie d'une prise de parole à la main

> **Absorbée par S24 (ADR-0031).** Le mainteneur ajoute ses prises de parole par l'interface de contribution, comme un
> contributeur. La fiche reste pour mémoire.

- **Objectif** : le mainteneur ajoute une prise de parole en une commande, sans écrire de JSON, pour tester le produit sur
  ses propres exemples.
- **Prérequis** : S03, S32.
- **Tâches** : une commande `paroles add statement` (options ou questions posées une à une) : personne (QID ou nom pris
  dans le registre, jamais un nom libre), adresse de la source, type de source, date (avec sa précision), langue, licence,
  texte exact (ou fichier) ; elle construit une entrée `paroles.statement/1` (attribution `manual`, adaptateur `manual`),
  l'affiche, demande confirmation, puis la passe par le même code que `paroles import` ; l'entrée est aussi ajoutée à un
  fichier local hors du dépôt (`data/manual/`, ignoré par git) pour pouvoir reconstruire la base ; les passages créés sont
  vectorisés et reçoivent leurs thèmes tout de suite, pour être trouvés par la recherche.
- **Fichiers** : `cli/add.py` (ou `cli/data.py`), `application/…`, `.gitignore`, `docs/ops/dev.md`.
- **Critères d'acceptation** :
  - une prise de parole ajoutée est trouvée par `paroles search` et sur le site, avec sa source ;
  - la même entrée ajoutée deux fois ne crée pas de doublon ;
  - refus sans adresse, sans licence, avec une personne absente du registre ou un texte vide ; rien n'est écrit avant la
    confirmation ;
  - aucun chemin d'écriture nouveau : l'entrée passe par la validation et le pipeline de l'import.
- **Tests** : construction de l'entrée (unitaire) ; refus (paramétré) ; ajout puis recherche (intégration) ; idempotence.
- **Risques** : une saisie inexacte d'une personne réelle : la commande rappelle la règle (mots exacts, source réelle) ;
  les données saisies restent locales.
- **Durée** : 4 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/11-format-entree.md, ADR-0011 and ADR-0030, and the code of `paroles import`.
Goal: `paroles add statement` lets the maintainer add one statement by hand, through the same validation and
pipeline as `paroles import` (never a direct write). It builds a paroles.statement/1 entry (attribution manual, adapter
manual), shows it, asks for confirmation, imports it, appends it to a git-ignored file in data/manual/, then embeds and
labels the new passages so the search finds them. The person comes from the registry, never from a free name.
Tests first: entry building, refusals, add then search (integration), idempotency. Document it in docs/ops/dev.md.
```

### S34 · Comptes X des personnes et tweets saisis par leur adresse

> **Intégrée à S21 (ADR-0031).** Les comptes X des personnes et la lecture d'un tweet par oEmbed deviennent la
> vérification d'une contribution de type tweet ; l'ajout passe par l'interface de contribution (S24), pas par une
> commande. Le reste de la fiche (règles, critères, risques) s'applique.

- **Objectif** : une personne a ses comptes X ; le mainteneur colle l'adresse d'un tweet, l'outil en lit le texte, le
  mainteneur confirme, et le tweet apparaît dans les résultats : « Contre · X · 22/03/2023 · lien ».
- **Prérequis** : S02, S33.
- **Tâches** :
  - comptes X de la personne : propriété Wikidata P2002 lue à `registry sync`, plus une surcharge dans `persons.yaml`
    (comptes vérifiés à la main) ; stockés sur la personne (migration) ; affichés sur la page de profil ;
  - `paroles add tweet URL --person QID` : adresse `x.com` ou `twitter.com` reconnue (`/status/<id>`) ; texte lu par le
    point oEmbed public de X (`publish.x.com/oembed`, sans clé ; ⚠️ à vérifier en vrai), au travers du client protégé
    contre les adresses internes ; texte, compte auteur et date extraits de la réponse ; le compte doit être un compte
    enregistré de la personne ; retweet refusé ; dans une citation de tweet, seul le texte de la personne ; affichage,
    confirmation, puis le chemin de S33 (source `social_post`, éditeur `x.com`, licence `all-rights-reserved`,
    `external_id` = identifiant du tweet, adresse canonique, date au jour) ;
  - si oEmbed ne répond pas : le texte recopié à la main avec l'adresse, signalé comme tel dans la provenance ;
  - affichage : le type de source « X » et la date sur la carte d'un passage (`fr.ts`) ;
  - pas de moissonnage, aucune clé de l'API de X.
- **Fichiers** : `adapters/sources/x_oembed.py`, `adapters/sources/wikidata.py`, `domain/…`, migration, `cli/add.py`,
  `data/registry/persons.yaml` (schéma), `frontend/src/…`, `docs/11-format-entree.md`.
- **Critères d'acceptation** :
  - un tweet ajouté par son adresse est trouvé par la recherche et affiché avec « X », sa date et son lien ;
  - refus : compte qui n'est pas celui de la personne, retweet, adresse qui n'est pas un tweet ;
  - aucun tweet réel dans le dépôt : les fixtures sont des réponses oEmbed fictives (compte et texte inventés) ;
  - les tests n'appellent jamais X.
- **Tests** : analyse de l'adresse (paramétré) ; lecture d'une réponse oEmbed fictive (texte, compte, date) ; refus ;
  comptes lus de Wikidata (réponse enregistrée) ; ajout puis recherche (intégration) ; carte « X » (frontend).
- **Risques** : le point oEmbed n'est pas contractuel ; un tweet supprimé laisse un lien mort (archive à S21) ; questions
  juridiques au point 25 de la checklist.
- **Durée** : 8 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, ADR-0030, docs/11-format-entree.md, adapters/sources/wikidata.py and the S33 command.
Goal: persons have X accounts (Wikidata P2002 at registry sync, plus a checked override in persons.yaml), and
`paroles add tweet URL --person QID` adds one tweet: parse the URL, read the text through X's public oEmbed endpoint
(through the SSRF-safe client), check that the author is a registered account of the person, refuse retweets, keep only
the person's own text, show it, ask for confirmation, then import it through the S33 path (social_post, x.com,
all-rights-reserved, external_id = tweet id, day precision). No scraping, no X API key. Fixtures are fictional oEmbed
answers (invented account and text); tests never call X. The passage card shows "X" and the date.
Check first that the oEmbed endpoint still answers without a key, and stop and tell me if it does not.
```

### S35 · Plus de données : autres législatures de l'Assemblée nationale

- **Objectif** : agrandir la base avec les comptes rendus des 16ᵉ et 15ᵉ législatures (2017–2024), pour les personnes du
  registre ; vérifier que la recherche tient à cette taille.
- **Prérequis** : R09 ; accord du mainteneur avant toute reconstruction de la base de dev.
- **Tâches** :
  - examiner les données ouvertes de l'Assemblée nationale pour ces législatures (⚠️ le format des comptes rendus de la 15ᵉ
    peut différer de celui de la 17ᵉ : le montrer avant de coder) ;
  - `paroles adapt an` pour une législature donnée ; l'attribution reste celle des identifiants officiels ;
  - importer, découper, vectoriser, attribuer les thèmes ; noter les volumes ;
  - mesurer la taille de la base et la latence de la recherche (EXPLAIN de la recherche vectorielle et plein texte) ;
  - écrire dans `docs/ops/dev.md` comment passer plus tard à un Postgres hébergé (Supabase ou autre, région UE) :
    extensions nécessaires (pgvector, `unaccent`), configuration `paroles_fr`, sauvegarde puis restauration ;
  - venus de S25 par S37 (décision du mainteneur du 2026-12-22) : les éléments qu'un import du mainteneur
    (`paroles import`) met en attente d'un modérateur sont décidés sur le site, comme une contribution retenue (la file
    en donne aujourd'hui le nombre, « S35, pas encore sur le site ») ; et la « suite de S20 » : une entrée d'import aux
    mots inchangés dont seule la source change, et que ses vérifications retiendraient, va dans la file comme une
    correction à relire.
- **Critères d'acceptation** :
  - Jean-Luc Mélenchon (député de 2017 à 2022) a des prises de parole de la 15ᵉ législature ;
  - un réimport ne crée pas de doublon ;
  - la recherche garde les cibles de latence de S11 à la nouvelle taille.
- **Tests** : l'adaptateur sur un petit extrait de chaque législature (fixture sous Licence Ouverte) ; idempotence.
- **Risques** : format différent ; temps de vectorisation (lot sur GPU possible, `docs/ops/gpu-batch.md`) ; R10 devient
  sans objet tant que S08b n'est pas faite.
- **Durée** : 8 h.
- **S35a, faite le 25 décembre 2026** (ADR-0040) :
  - **format** : le même XML dans les trois législatures ; la 15ᵉ ne donne l'heure que de 2 % des paragraphes. Il n'y a pas
    d'archive de ce format pour la 14ᵉ ;
  - **adaptateur v7** : une séance datée hors de sa législature ne donne rien (une seule dans les trois archives, que la 15ᵉ
    a sous son vrai numéro), et seize didascalies de plus sont retirées de la 15ᵉ ; la 17ᵉ et la 16ᵉ ne changent pas
    (`docs/11-format-entree.md` §11.10) ;
  - **base de dev** : 11 716 prises de parole de plus (14 152 en tout, 30 228 passages, 395 Mo), dont 606 de Jean-Luc
    Mélenchon dans la 15ᵉ ; un second import n'a rien créé ;
  - **latence sur le Mac**, par l'API : premier passage en 0,67 s et tout en 2,2 s, modèles chargés ; 3,4 s et 5,0 s à
    froid. Cibles de S11 tenues (mesures dans `docs/ops/dev.md`, « Jeu de départ ») ;
  - **Postgres hébergé** : un guide dans `docs/ops/dev.md`, pas essayé ;
  - les fixtures sont synthétiques, dans la forme de chaque législature (décision du mainteneur), et non des extraits
    réels ; les archives entières sont lues par les tests `slow`.

**Prompt Claude Code :**
```
Read CLAUDE.md, ADR-0011, ADR-0030, adapters/sources/an_syceron.py and docs/ops/dev.md.
Goal: import the National Assembly records of the 16th and 15th legislatures for the persons of the registry.
Step 1: find the open data files of both legislatures, show me their format next to the 17th's, and STOP.
Step 2: let `paroles adapt an` take a legislature; fixtures are short Etalab excerpts; tests first.
Do not rebuild my dev database without my go-ahead. Then measure the database size and the search latency, and document
in docs/ops/dev.md how to move later to a hosted Postgres (extensions, FTS config, dump and restore).
```

- **S35b, faite le 25 décembre 2026** (ADR-0041) : ce qu'un import met en attente se décide sur le site.
  - **File et fiche** : section « Éléments d'import à décider » de `/moderation`, page `/moderation/import/[id]` (avant,
    après, propos qui partagent la source), quatre routes `/v1/moderation/imports` ;
  - **suite de S20** : un changement de la source seule attend une fois pour toute la source, sans attestation ;
  - **réimport** : la même entrée n'attend jamais deux fois, la plus récente remplace l'ancienne, une entrée refusée ne
    revient pas ;
  - **revue du schéma** : trois défauts trouvés et corrigés, chacun avec son test ; le plus grave, une correction refusée
    était publiée si son éditeur devenait officiel ;
  - **écart au plan** : pas de migration (l'index prévu existait depuis la 0009) ; deux tests de S20 changés, un changement
    de source retenu se compte maintenant `held_for_review` et non `unchanged` ;
  - **limite** : une décision à la fois (voir « Suivi » de l'ADR-0041).

**Prompt Claude Code (S35b) :**
```
Read CLAUDE.md, ADR-0033, ADR-0036, ADR-0041, docs/11-format-entree.md §11.5, application/import_statements.py and
application/review_contributions.py.
Goal: a moderator decides on the site the entries a maintainer's import held.
- Import: the same entry waits once, whenever it was downloaded; a newer one replaces it; a change of a source alone waits
  once for all its statements; a refused entry never comes back nor is published by an import.
- application/review_imports.py: list, sheet (before, after, what shares the source), approve, refuse. Words need both
  attestations; a hidden statement stays hidden; words removed for a legal reason are never approved; what changed since it
  was read is refused. Write through EntryWriter, with a revision, a moderation_action and an audit event; no mail.
- API: /v1/moderation/imports (list, item, approval, rejection), a moderator's session and the site's origin.
- Site: a section of /moderation and /moderation/import/[id], strings in fr.ts; one browser test with an invented import.
Tests first. Ask the schema-reviewer. Do not touch my dev database.
```

### S36 · Refonte du site

- **Décidé avec le mainteneur le 2026-12-25**, sur une maquette (ADR-0042) : un style éditorial pour tout le site ; une
  nouvelle disposition pour les pages de lecture seulement ; la recherche pour accueil ; un résultat en une barre et deux
  colonnes légères.
- **Prérequis** : S35. **Aucune migration, aucune dépendance.**
- **S36a** : couleurs, police, en-tête, accueil, annuaire `/personnes` et `GET /v1/persons/covered`.
- **S36b** : résultat (barre, cartes légères avec « Plus », choix Pour/Contre sur un téléphone), profil, prise de parole.
- **Critères d'acceptation** : « Pour » et « Contre » toujours présentes ; la conclusion est celle de l'API ; les mots
  restent exacts et dans leur langue ; la vérification et le contributeur restent visibles sans clic ; aucune violation axe
  en clair ni en sombre ; aucun défilement horizontal à 360 px ; aucune page n'enfreint la politique de sécurité.
- **Résultat de S36a (2026-12-25)** :
  - `GET /v1/persons/covered` (`test_api_profile.py`, tests `covered`) : personnes actives, compte du profil, limite, total ;
    11 ms sur la base de développement ;
  - style : `globals.css`, `styles.ts`, police Newsreader servie par le site ; contraste vérifié par `theme.test.ts` ;
  - accueil et annuaire : `home.test.tsx`, `person-directory.test.tsx`, `pages.test.tsx`, `search-form.test.tsx` ; dans le
    navigateur `home.spec.ts` (ancien lien, profil, police, axe clair et sombre, sans JavaScript) et `responsive.spec.ts` ;
  - `/recherche` redirige vers `/` ; les liens internes y mènent directement.
- **Résultat de S36b (2026-12-25)** :
  - résultat : barre (`conclusion-block.test.tsx`), carte légère et « Plus » (`passage-card.test.tsx`), choix d'un côté sur un
    téléphone (`stance-columns.test.tsx`), lien vers le profil (`claim-result.test.tsx`) ;
  - prise de parole et profil en deux colonnes sur un écran large ;
  - dans le navigateur (`responsive.spec.ts`) : un côté à la fois à 360 px, deux colonnes à 1 200 px, aucun défilement
    horizontal, aucune violation axe en clair ni en sombre sur le résultat, la prise de parole et le profil.

**Prompt Claude Code (S36) :**
```
Read CLAUDE.md, ADR-0010, ADR-0023, ADR-0024, ADR-0028, ADR-0042 and the reader pages in frontend/src.
Goal: an editorial look for the whole site, and a new layout for the pages readers use.
S36a: colours, serif font served by the site, header, search as the home page, directory of the people covered.
S36b: result (bar, two light columns, phone switch), profile, statement.
Keep: Pour and Contre both always present, conclusion computed by the API, quotes verbatim in their language,
verification label and contributor always visible, strings in fr.ts, no inline style (CSP), axe and e2e tests.
Contribution, account and moderation pages take the look, not a new layout. No LLM, no new package.
Tests first. Do not touch my dev database.
```

### Couche LLM (après un produit qui marche)

Quand le produit sans LLM est validé : R06 (premier appel réel), Mistral comparé au NLI sur le même split avant de
l'allumer, la synthèse rallumée avec ses contrôles (ADR-0010, ADR-0019), Langfuse vérifié, R08 si la latence manque sa
cible. Chaque appel payant est annoncé avec son coût avant d'être lancé.

---

## Sources (après le MVP, ADR-0011)

Chaque nouvelle source est un **adaptateur** qui produit des entrées au format `paroles.statement/1` (`docs/11-format-entree.md`) ; aucune n'écrit directement en base.

### S05 · Pipeline audio : récupération locale, Voxtral, attribution des locuteurs, validation

> **Reporté (ADR-0011).** Le numéro est gardé. Les prises de parole validées entreront par le format `paroles.statement/1` (méthode d'attribution `manual` après validation).


- **Objectif** : transcrire ~150 épisodes et obtenir des `Statement` attribués **et validés par un humain**.
- **Prérequis** : S01, S02 ; clé API Mistral ; choix des 2 ou 3 émissions (**podcasts de préférence**) dans `publishers.yaml`.
- **Tâches** : port `Transcriber` et adaptateur Voxtral (diarisation, horodatage au mot, découpage si > 3 h) ; adaptateur factice pour les tests ; CLI locale `paroles media fetch --feed <rss> --since …` (+ `--youtube <url>` via yt-dlp, **en local seulement**) qui transcrit puis envoie à `POST /admin/transcripts` ; suppression de l'audio ; tâche `attribute_speakers` (indices LLM + métadonnées ; empreinte vocale en option derrière un drapeau) ; page d'administration minimale (FastAPI + HTMX, ou une page Next.js protégée) pour valider ; `materialize_statements` après validation.
- **Fichiers** : `ports/transcriber.py`, `adapters/ml/voxtral.py`, `adapters/sources/rss_podcast.py`, `cli/media.py`, `application/speaker_attribution.py`, `api/routes/admin_transcripts.py`.
- **Critères d'acceptation** :
  - Un épisode de test passe de bout en bout : audio → transcription stockée (`raw` conservé) → attributions proposées → validées → `Statement` avec `start_ms` et `end_ms`.
  - Aucun `Statement` n'est publié tant qu'une attribution n'est pas `validated`.
  - Le lien source généré ouvre le média au bon horodatage (±2 s).
  - Le coût est journalisé par épisode (minutes × tarif) dans `ingestion_run.stats`.
- **Tests** : contrat `Transcriber` (adaptateurs factice et Voxtral sur cassette) ; attribution sur une transcription enregistrée ; règle « pas de publication sans validation ».
- **Risques** : chevauchements dans les débats ; blocage YouTube (d'où l'exécution locale) ; coût ASR → `--max-minutes` et confirmation interactive.
- **Durée** : 14 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.1 and docs/03-architecture.md §3.3.2.
Goal: audio pipeline producing human-validated, speaker-attributed Statements. The server must NEVER download from YouTube.
1) ports/transcriber.py: Transcriber protocol -> Transcript(segments with speaker_label, start_ms, end_ms, words[]).
   adapters/ml/voxtral.py (Mistral API, diarization + word timestamps; split files > 3h; record engine/version/raw JSON)
   and adapters/ml/fake_transcriber.py. Contract test suite both must pass (Voxtral via recorded cassette).
2) cli/media.py: `paroles media fetch --feed URL --since DATE [--max-minutes N] [--youtube URL]` runs on my LOCAL machine:
   downloads audio to a temp dir (feed enclosure; yt-dlp only for --youtube), transcribes, POSTs to /admin/transcripts
   with source metadata, deletes audio. Ask for confirmation showing estimated cost before transcribing.
3) application/speaker_attribution.py: propose SpeakerAttribution per speaker label using (a) LLM text cues with structured output
   returning evidence spans that MUST exist verbatim in the transcript (reject otherwise), (b) episode guest metadata.
   Voiceprint matching behind a feature flag only (stub interface, not implemented now).
4) Admin UI (protected, minimal): list transcripts, show each speaker's 3 longest segments + proposed person + evidence,
   buttons validate / change person / mark interviewer / unknown. On validation -> materialize Statements (+ ContextTurns for others).
Rule to test: no Statement from a transcript is public until all its subject speakers are validated.
```

### S31 · Importeur vie-publique.fr (avec segmentation en tours de parole)

> **Reporté (ADR-0011).** Le fichier `vp_discours.json` de la DILA ne contient que des métadonnées ; les textes ne sont que sur le site, qui bloque les clients automatisés. Préalable : un accès aux textes accordé par la DILA. L'importeur sera un adaptateur qui produit des entrées au format `paroles.statement/1`, sans écrire directement en base.


- **Objectif** : importer les discours des personnalités du registre depuis 2017, avec **uniquement leurs propres mots** comme `Statement`.
- **Prérequis** : S02. Lire la spécification DILA (`Specifications-datagouv-referentiel-discours_V1_*.pdf`) et inspecter 20 entrées réelles (déclarations, entretiens, conférences de presse).
- **Tâches** : téléchargement de `vp_discours.json` (ETag, checksum) ; modèle Pydantic d'une entrée ; **correspondance des intervenants** (champ d'intervenants ⚠️ ou titre « Déclaration de M. X… »), puis résolution vers `person` par alias ; **segmentation des entretiens en tours** (heuristiques sur les marqueurs de question des journalistes, noms en capitales, « Q - » ⚠️ à confirmer sur les données) ; création `Contribution(bot)` → vérifications → `Source` + `Statement` + `ContextTurn` ; rapport d'import (compteurs, cas non résolus en CSV pour revue).
- **Fichiers** : `adapters/sources/vie_publique.py`, `pipelines/ingest_text.py`, `domain/turns.py`, `cli/ingest.py`, `tests/fixtures/vie_publique/*.json`.
- **Critères d'acceptation** :
  - Sur 30 entrées de test annotées à la main (fixtures), la segmentation des tours atteint **≥ 95 %** de tours correctement attribués (personne ou intervieweur).
  - **0** question de journaliste stockée comme `Statement` sur les fixtures.
  - Un réimport ne crée aucun doublon ; une entrée modifiée à la source crée une révision.
  - Le rapport liste les discours à plusieurs intervenants non résolus.
- **Tests** : parseur (unitaire, paramétré par fixture), idempotence (intégration), propriété : la concaténation des tours égale le texte source normalisé (aucune perte de texte).
- **Risques** : **le plus gros risque de qualité de données du MVP**. Format des entretiens hétérogène → règles plus file « à revoir » ; ne jamais deviner.
- **Durée** : 10 h.

**Prompt Claude Code :**
```
Read CLAUDE.md (non-negotiable principles!), docs/03-architecture.md §3.3.1.
Goal: import vie-publique.fr public speeches for in-scope persons since 2017, storing ONLY the person's own words as Statements.
Step 1 (do this before coding the parser): download a sample of the DILA JSON (or use tests/fixtures/vie_publique/ if I already put files there),
print the schema, and show me 5 interview-type entries so we agree on turn-segmentation heuristics. STOP and wait for my confirmation.
Step 2: implement
- adapters/sources/vie_publique.py: download with ETag/If-Modified-Since, sha256, Pydantic model of an entry.
- domain/turns.py: pure function segment_turns(text, speakers) -> list[Turn(speaker_raw, role, text, char_start, char_end)].
  Never guess: ambiguous segments get role=unknown and are excluded from Statements but kept as context.
- pipelines/ingest_text.py: for each entry, create a bot Contribution -> run checks (schema_valid, duplicate, publisher_allowlist)
  -> Source(kind=speech_text, license='etalab-2.0') + Statements (person's turns only, verification_level=official) + ContextTurns.
- CLI: `paroles ingest vie-publique --since 2017-01-01 [--limit N] [--dry-run]` producing a report (counts + unresolved CSV).
Tests: parametrized fixtures with hand-labeled expected turns (I will label ~30; create the fixture format and 5 examples),
property test: concatenation of turns == normalized source text; idempotency integration test.
Acceptance: >=95% correct turns on fixtures, zero interviewer questions stored as Statement.
```

---

## V2 : couche communautaire (contribution + vérification automatique qui étiquette)

> Politique de publication : ADR-0009 et `03-architecture.md` §3.7. La vérification **étiquette** (auto_verified, quote_found_unrated_source, unverifiable) et **ne bloque que les contradictions**. Ajouter à S24 (déplacés de S20 par ADR-0033) : `POST /v1/persons` (ajout par QID Wikidata, statut `proposed` sans QID), profil public `GET /v1/users/{handle}` (après le retrait des pseudonymes libérés, S21), interrupteur « Inclure les contributions non vérifiées » dans la recherche.

> Avant de démarrer : **ouvrir l'ADR d'authentification** et **faire valider le parcours de contribution par un juriste** (statut d'hébergeur, modération a priori des contenus en attente).

> **Avancée juste après S32 et testée en local (ADR-0031, 16 décembre 2026).** L'ADR d'authentification s'écrit à S19 ;
> l'avis du juriste est exigé avant l'**ouverture publique**, pas pour les tests en local. Aucun service payant : les
> appels extérieurs gratuits (lecture d'une page source, oEmbed de X) sont permis, l'archivage Wayback est éteint par
> défaut. GitHub OAuth (S19) attend la mise en ligne : en local, le lien magique s'affiche dans la console
> (`PAROLES_MAIL_BACKEND=console`).

### S19 · Comptes et authentification

- **Objectif** : comptes contributeurs (e-mail avec lien magique + OAuth GitHub), rôles, suppression de compte RGPD.
- **Tâches** : ADR auth (FastAPI Users ou autre, à réévaluer) ; port `AuthService` ; sessions par cookie `HttpOnly` et `SameSite=Lax` ; vérification de l'e-mail ; e-mail chiffré ; export et suppression de compte ; CGU acceptées et versionnées ; anti-abus à l'inscription (limitation de débit, captcha respectueux de la vie privée ⚠️ type ALTCHA ou Friendly Captcha).
- **Critères d'acceptation** : inscription, connexion et déconnexion testées en E2E ; suppression de compte = anonymisation du contributeur (les contributions restent sous `deleted-user-xxxx`, conformément aux CGU) ; aucun e-mail en clair en base.
- **Durée** : 8 h.

- **Résultat (2026-12-16)** (ADR-0032) :
  - **sans bibliothèque** (FastAPI Users écartée) : lien par courriel seulement, jeton à usage unique de 15 minutes
    gardé sous son SHA-256, lien `…/connexion/lien#<jeton>` envoyé au clic sur un bouton ; session dans un cookie
    `HttpOnly`, `SameSite=Lax`, 30 jours, `Secure` et `__Host-` derrière https ; contrôle de l'`Origin` sur chaque
    route de compte qui change quelque chose (CSRF) ; même réponse pour toute adresse, même au-delà de sa limite
    (pas d'énumération ; seule la limite par client répond 429) ; adresse chiffrée
    (`PAROLES_PII_KEY`) et retrouvée par une empreinte HMAC (`PAROLES_AUTH_SECRET`) ; CGU versionnées
    (`2026-12-16`, lue dans `cgu.md`) ; export JSON et suppression par anonymisation, aussi en ligne de commande
    (`paroles admin delete-account`) ; liens et sessions purgés le lendemain de leur fin (migrations 0030 à 0032) ;
  - **revue** (schéma, cinq relectures croisées, puis deux relectures des correctifs) : un ordre de verrous unique
    (suppression contre ouverture d'un lien, contre une demande de lien, contre une rotation de la clé, deux
    suppressions ; plusieurs liens ou plusieurs sessions toujours verrouillés dans l'ordre de leurs identifiants,
    purge comprise, migrations 0031 et 0032) ; une demande écartée par la limite d'une adresse compte encore pour son client ; limite par adresse silencieuse ; origines comparées comme
    un navigateur les écrit ; erreurs des routes de compte en `no-store` ; appels du site hors compte en
    `credentials: "same-origin"` (la préproduction protégée par mot de passe) ; `add-moderator` sans pseudonyme dans
    l'audit ; ligne `account_deleted` aussi en ligne de commande ;
  - **critères d'acceptation** : inscription, connexion et déconnexion en E2E (`frontend/tests/e2e/account.spec.ts` :
    inscription par le lien reçu puis déconnexion, nouvelle connexion, export et suppression ; axe ; sans
    JavaScript) ; suppression = anonymisation en `deleted-user-<12 hex>`, les contributions restent
    (`test_deleting_an_account_anonymizes_it_and_ends_its_sessions`,
    `test_after_deletion_a_contribution_shows_the_anonymous_handle`) ; aucune adresse ni aucun jeton en clair en
    base (`test_no_address_nor_token_is_stored_in_clear` parcourt toutes les colonnes de texte, JSON et binaires), ni
    dans les journaux, l'audit ou les erreurs
    (`test_no_address_token_handle_or_hash_reaches_the_logs_answers_or_audit`) ;
  - **écarts** : pas d'OAuth GitHub ni de captcha en local ; une preuve de travail sans cookie ni service tiers (type
    ALTCHA, avec un délimiteur après l'expiration, CVE-2025-68113) est à construire avant l'ouverture publique, avec
    OAuth ; la vérification de l'e-mail est l'ouverture du lien ; un seul jeu de CGU, sans route de nouvelle
    acceptation (à faire quand le texte changera) ;
  - **à trancher** : réutilisation d'un pseudonyme libéré par une suppression (tranché par ADR-0033 : retiré pour
    toujours, gardé en empreinte HMAC ; à construire avec S21) ; ⚠️ conservation d'un an
    des données d'identification (décret n° 2021-1362) et durée d'inactivité, avec le juriste ; limite des retours
    par compte (S24) ; routes de modération authentifiées (S25) ; qui connaît une adresse peut épuiser ses limites
    (preuve de travail à l'ouverture) ; rotation de `PAROLES_AUTH_SECRET` (non construite) ; droit `UPDATE` de
    `app_user` à restreindre par colonnes ;
  - **en local** : ajouter `PAROLES_AUTH_SECRET` à `.env`, puis `make migrate` (migrations 0029 à 0032) ; le lien
    s'imprime dans le terminal de `make api` (`docs/ops/dev.md`, « Comptes »).

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/adr (auth ADR), docs/08-legal-checklist.md (RGPD items).
Goal: contributor accounts. Implement behind ports/auth.py so the provider can change.
Magic-link email + GitHub OAuth, HttpOnly SameSite=Lax session cookies, CSRF protection for state-changing routes,
email stored encrypted + hashed for lookup, ToS version acceptance stored, account export (JSON) and deletion (anonymize to deleted-user-<id>,
keep contributions per ToS), rate-limited signup with privacy-friendly captcha (propose options). E2E tests for the full flow.
```

### S20 · API de contribution et machine à états

- **Tâches** : `POST /v1/contributions` (types `add_source` et `add_statement` en premier) ; schémas de payload versionnés ; **URL obligatoire**, horodatage obligatoire pour l'audio et la vidéo, **aucun fichier téléversé** ; quotas par niveau de réputation ; état visible par le contributeur ; contenus en attente **jamais** publics.
- **Critères d'acceptation** : une soumission sans URL ou avec un fichier est rejetée (422) ; une contribution en attente n'apparaît dans aucune route publique (test sur toutes les routes de lecture) ; les transitions respectent la machine à états du domaine (réutilisée).
- **Durée** : 8 h.

- **Résultat (2026-12-17)** (ADR-0033) :
  - **rien n'est publié en S20** : une proposition est une contribution `add_statement` (version 1) en `submitted`,
    la file de S21, et son `payload` est l'**entrée `paroles.statement/1`** qu'elle devient (licence
    `all-rights-reserved`, attribution `manual`, provenance `contribution`) ; aucune source, prise de parole ni
    passage n'est écrit avant les vérifications ;
  - **quatre routes de session** : `POST /v1/contributions` (201 et `Location`), `GET /v1/contributions` (les
    siennes, curseur), `GET /v1/contributions/{id}` (celle d'un autre : le même 404 qu'un identifiant inconnu),
    `POST /v1/contributions/{id}/withdrawal` (seulement depuis `submitted`, sinon 409) ; cookie, origine vérifiée,
    `no-store` et `noindex`, erreurs comprises ;
  - **règles** : une personne active ; la page d'un site public (ni IP sous aucune forme, ni port, ni identifiants,
    ni nom réservé), gardée sans paramètres de partage ; le moment des mots pour l'audio et la vidéo (dans une
    journée), aucun pour un texte ; 3 000 caractères au plus (`PAROLES_CONTRIBUTION_MAX_QUOTE_CHARS`) ; 20
    contributions par compte et par jour, retirées comprises (`PAROLES_CONTRIBUTION_LIMIT`, `…_WINDOW_S`) ;
  - **verrous** : tout changement des contributions d'un compte tient d'abord la ligne du compte
    (`FOR NO KEY UPDATE`) et relit sa suppression ; la suppression d'un compte retire ses contributions qui
    attendent ; migration 0033 : index `(contributor_id, created_at, id)`, et le rôle applicatif ne modifie plus que
    le statut et la décision d'une contribution ;
  - **corrigé en chemin** : une entrée d'import retenue pour relecture réécrivait la source partagée avec des propos
    publics (titre, éditeur visibles sur la frise) ; une erreur du format d'entrée répétait la valeur reçue ;
  - **revue** (concurrence, sécurité, contrat et tests, schéma ; chaque constat vérifié par un second agent ; 5
    confirmés, mineurs, 1 écarté) : la correction de la source d'un propos masqué par un modérateur, aux mots
    inchangés, était perdue ; `.intranet` et `.private` passaient pour des sites publics ; un test d'API envoie
    maintenant une vidéo avec son moment ; les tests de verrous attendaient 0,3 s au lieu de voir les changements
    attendre le compte, et T16 vérifie le quota ; écarté : le 413 du plafond de corps n'est déclaré par aucune
    route (convention du projet, pas de S20) ; schéma et migration 0033 : rien à redire. Puis une relecture des
    correctifs (2 relecteurs, contre-vérifiés ; 3 confirmés sur 5) : une entrée aux mots inchangés réécrivait sa
    source sans ses vérifications (un éditeur inconnu du registre effaçait celui d'une source partagée sous des
    propos `official`, défaut antérieur à S20) : la règle est maintenant une, une source n'est écrite que par une
    entrée que ses vérifications publient, jamais sous un propos qui attend une relecture ; l'attente des tests de
    verrous comptait n'importe quel verrou (un retrait qui verrouillait sa contribution avant le compte, ordre qui
    s'interbloque avec une suppression, passait) ; quatre mutations font échouer ces tests ;
  - **écarts** (décidés avec le plan) : `add_source` abandonné (une source entre avec ses mots) ; un seul quota, sans
    niveau de réputation ni limite par client (S21) ; pas encore de résultats de vérification ni de file de tâches
    (S21) ; profil public, `POST /v1/persons` et nouvelle acceptation des CGU déplacés à S24 ;
  - **critères d'acceptation** : sans URL ou avec un fichier → 422 (ou 413), rien d'écrit, rien de répété
    (`test_a_submission_without_a_url_or_with_a_file_is_refused`,
    `test_a_source_that_is_not_the_page_of_a_public_site_is_refused`) ; rien en attente sur aucune route publique
    (`test_every_route_is_classified`, `test_content_that_waits_never_reaches_a_public_read`,
    `test_content_that_waits_is_answered_as_unknown`) ; transitions par la machine à états
    (`test_a_contributor_withdraws_only_a_submitted_contribution`,
    `test_deleting_an_account_withdraws_its_submitted_contributions`) ;
  - **en local** : `make migrate` (migration 0033) ; pas encore de page (S24) : la recette curl est dans
    `docs/ops/dev.md`, « Contributions ».

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/03-architecture.md §3.4.5 and §3.6.
Goal: contribution submission API reusing the domain state machine and the bot pipeline.
- Versioned Pydantic payload schemas: add_source{url, kind, published_at?}, add_statement{source_url, person_id, quote_text,
  char_hint? | start_ts, end_ts for AV}. URL mandatory, timestamps mandatory for AV, NO file upload field anywhere.
- Quotas per reputation tier (settings). Contributor can see status + check results of own contributions.
- Enqueue verification tasks on submit. Test: a parametrized test hitting EVERY public read route asserting pending items never leak.
```

### S21 · Vérification automatique des textes et archivage

> **ADR-0031** : S21 vérifie aussi les **tweets** (ex-S34) : lecture du tweet par le point oEmbed de X (texte, compte,
> date). L'archivage Wayback est éteint par défaut en local. **ADR-0034, points 13 à 15** (qui modifient ADR-0030) :
> seul un compte vérifié par le mainteneur (`persons.yaml`, `x_accounts`) publie un tweet sans relecture ; un compte
> connu seulement par Wikidata (P2002), un autre compte, un retweet, des mots que le tweet met entre guillemets et un
> tweet indisponible attendent une relecture.

> **ADR-0033** : S21 part des contributions en `submitted` (une entrée `paroles.statement/1` dans `payload`) : les
> prendre en suivant la règle de verrouillage (la ligne du compte d'abord), les vérifier, les décider
> (`decide_publication`) et les écrire par le chemin de l'import ; montrer les résultats des vérifications dans
> `GET /v1/contributions/{id}` ; tracer chaque transition dans l'audit ; `verification_check` en ajout seul ; ajouter le
> niveau « régulier » et une limite par client au quota ; **retirer pour toujours les pseudonymes libérés** (empreinte
> HMAC) avant la première publication d'une contribution.

- **Tâches** : `Fetcher` (httpx, respect de robots.txt, limitation par domaine, User-Agent explicite) ; extraction trafilatura ; normalisation ; RapidFuzz avec seuils 95 / 85 ; contrôle de liste blanche des éditeurs ; détection de doublon (empreinte de la citation normalisée + trigrammes) ; archive Wayback (SPN2, file d'attente, ralentissement progressif) ; instantané interne privé (HTML gzip + SHA-256) ; jeu d'évaluation de vérification (100 cas : vrais, altérés, paraphrases, hors page) ; seuils calibrés et ADR.
- **Critères d'acceptation** : sur le jeu de vérification, faux positifs (citation altérée vérifiée) ≤ 1 %, rappel des vraies citations ≥ 90 % ; une erreur 429 du Wayback ne bloque pas la vérification (archive `pending`, nouvelle tentative).
- **Durée** : 10 h.
- **Résultat (2026-12-18)** (ADR-0034, proposé ; migrations 0034 à 0037) :
  - **construit**, en six parties :
    - a : le jeu `verification_text_v1` (pages fictives, moitiés dev et test, test verrouillé), écrit **avant** le
      code par des agents qui ne le voyaient pas ; `paroles eval verification` ; la comparaison mot pour mot
      (`domain/quote_match.py`, méthode `verbatim/4`) : mots contigus, entre guillemets sauf chez un éditeur officiel
      ou parlementaire, les nombres, leurs signes et les symboles comptés comme des mots ; ce qui manque va en
      relecture avec son code ;
    - b : les pseudonymes d'un compte supprimé retirés pour toujours (empreinte HMAC, `retired_handle`) ;
      `verification_check` en ajout seul ; chaque transition d'une contribution dans l'audit ;
    - c : la lecture des pages protégée (`adapters/web/fetch.py`) : adresses publiques seulement, robots.txt, un
      seul site, 20 s, 5 Mo, l'extraction dans un processus fils sans réseau ;
    - d : la file `paroles contributions work` (`make worker`, service `worker` de Compose) dans `pipeline_step`
      (bail, pauses, 5 tentatives ; verrous : compte, contribution, éditeur, sources, mots) ; décision par
      `decide_publication` et écriture par l'`EntryWriter` partagé avec l'import ; deux niveaux de compte (nouveau,
      régulier ; quotas 20 et 100) ; doublons (refus si les mots sont déjà publiés pour la source, relecture s'ils
      recouvrent un autre propos, jamais de retour de mots que la modération a retirés) ; copies privées des pages
      (`data/snapshots`, purge à 365 jours) et preuves des contributions retenues ; le contributeur voit les
      contrôles (`GET /v1/contributions/{id}`) ;
    - e : les tweets lus par oEmbed (`adapters/web/x_oembed.py`, seule exception à robots.txt) ; les comptes X des
      personnes (`x_accounts` vérifiés dans `persons.yaml`, P2002 de Wikidata à titre indicatif) ; profil et carte
      d'un passage ; des mots qu'un tweet met entre guillemets vont en relecture ;
    - f : run unique sur test, revues de schéma et d'évaluation, documents.
  - **critères d'acceptation** :
    - faux positifs ≤ 1 % : 0,000 sur dev [0–0,021] et sur test [0–0,019] (cas écrits à la main : borne haute
      0,074 sur test) (`evals/results/2026-12-18_c54aa30_verification_text_v1-test_verbatim.json`, test CI
      `test_verification_gate.py` sur dev) ;
    - rappel ≥ 90 % : tenu sur les vraies citations sous une forme acceptée (`in_scope_recall`) : 1,000 sur dev,
      0,960 [0,865–0,989] sur test ; sur **toutes** les vraies citations, 0,585 sur test : les autres vont en
      relecture (incise retirée, phrase coupée, interview…), jamais en échec ;
    - 429 du Wayback : la Wayback Machine est reportée à S17b (ci-dessous) ; une panne passagère d'une page (408,
      429, 5xx, délai) attend et réessaie (`test_verify_contributions.py`, `test_x_oembed.py`) ;
  - **revues** : parties c, d et e relues chacune sous trois angles par des agents, puis corrigées, chaque
    correction précédée d'un test qui échouait. Trouvé et corrigé, entre autres : un jeu de caractères punycode qui
    bloquait la boucle ; des mots courts retirés par la modération qui revenaient dans une phrase plus longue ; un
    lien d'un autre site redirigé vers X qui contournait les règles des tweets ; une copie gardée de nouveau après
    expiration que la purge effaçait ; les mots qu'un tweet cite entre guillemets (de toute forme) publiés comme
    ceux de son auteur. Schéma (0035 à 0037) : rien de bloquant ;
  - **écarts** :
    - le jeu est `verification_text_v1` (pages fictives) au lieu de `verification_v1` sur de vraies pages ; ni
      rapidfuzz, ni seuils 95 / 85, ni trigrammes : les mêmes mots, dans le même ordre ;
    - la Wayback Machine est **reportée à S17b** (décision du mainteneur du 2026-12-18) ; S21 garde la copie
      privée de chaque page ;
    - pas de `verification_text_v2` (décision du mainteneur du 2026-12-18) : le jeu n'a ni signe ni symbole
      changé, ni tweet qui cite entre guillemets ; ces cas sont dans les tests unitaires ;
    - le correcteur de la partie e a affiché par une recherche le début de deux lignes de `test.jsonl` (pages
      tw-05, tw-06) ; rien n'a été réglé dessus ;
    - la limite par client attend l'ouverture publique ; le worker n'est pas encore dans `docker-compose.prod.yml`
      (S17b) ;
  - **suites** : S25 (relire les contributions retenues : relancer `verify_entry` sur la copie et son type de
    contenu ; refuser d'approuver un recouvrement d'un propos retiré pour motif légal) ; S08b (mesurer sur de vraies
    pages) ; la file relit et trie toutes les contributions qui attendent à chaque prise (à revoir avant les lots de
    S37) ; une source de milliers de propos (une séance) est chargée entière par le contrôle des doublons ; un
    compte X renommé puis repris par un autre reste vérifié jusqu'à ce que le mainteneur le retire ; la forme des
    réponses oEmbed d'un retweet ou d'un tweet citant n'est pas vérifiée en ligne ; une adresse soumise et son
    adresse finale peuvent faire deux sources ;
  - **en local** : `make migrate` (migrations 0033 à 0037) et `make seed` (le compte `bot:registry`) ; remplir
    `x_accounts` des personnes dans `persons.yaml`, puis `uv run paroles registry sync` ; `make worker` (recette :
    `docs/ops/dev.md`, « Vérification des contributions ») ; ADR-0033 et ADR-0034 à accepter.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.9.
Goal: automatic verification of text contributions + archiving.
- adapters/archive: wayback.py (SPN2 authenticated API, job polling, exponential backoff on 429, non-blocking), internal_snapshot.py
  (gzip HTML + sha256 to private S3 bucket; never publicly served).
- Fetcher: httpx, robots.txt respected, per-domain rate limit, explicit User-Agent with contact URL, size/time limits, content-type checks.
- Checks (plugins implementing ports.VerificationCheck): url_reachable, publisher_allowlist, text_match (trafilatura extract -> normalize
  [quotes, apostrophes, NBSP, case, ligatures, hyphenation] -> rapidfuzz partial_ratio, thresholds from settings), duplicate, archive_created.
- evals/datasets/verification_v1: build 100 cases (genuine, altered word, negation inserted, truncated, paraphrase, absent) from real pages
  (store snapshots as fixtures). `paroles eval verification` -> FPR/recall per category; tune thresholds; ADR.
```

### S22 · Vérification automatique de l'audio et de la vidéo

> **ADR-0031** : tant que la transcription automatique n'est pas branchée (Voxtral est payant), une contribution audio ou
> vidéo (texte transcrit par le contributeur, horodatage, lien) passe en `needs_review` et un modérateur la vérifie à
> l'horodatage. Le serveur ne télécharge jamais depuis YouTube.

- **Tâches** : récupération du segment [début − 20 s ; fin + 20 s] (côté **poste local ou worker selon la source** : les podcasts passent par le serveur, YouTube reste en local ou en file manuelle) ; transcription Voxtral ; alignement de la citation soumise sur la transcription (WER sur la meilleure fenêtre glissante) ; contrôle de liste blanche AV ; seuils ; affichage du diff au relecteur.
- **Critères d'acceptation** : sur 40 cas (vrais, altérés, mauvais horodatage), WER de seuil calibré, faux positifs ≤ 2 % ; une source YouTube non récupérable côté serveur passe en `needs_review` avec un motif explicite, sans erreur.
- **Durée** : 8 h.
- **Résultat (2026-12-24)**, la relecture humaine de l'ADR-0031, sans transcription (ADR-0039, proposé ; aucune
  migration, aucune dépendance) :
  - **déjà là avant S22** : le moment demandé à la proposition (S20), rien de téléchargé et la proposition en attente
    (`transcription_not_connected`, S21), l'approbation des mots du contributeur avec deux attestations (S25) ;
  - **construit** :
    - une adresse d'hébergeur de vidéos ou de sons (`domain/recordings.py`) ne se propose qu'en audio ou en vidéo
      (`recording_kind`) ; enregistrée comme un texte par un autre chemin, elle n'est jamais lue et la contribution
      est refusée (`recording_address_not_a_recording`) ;
    - les contrôles d'un audio ou d'une vidéo disent si son éditeur est au registre (la liste blanche) ;
    - l'API donne `moment` (`{start_ms, end_ms}`, pour un audio ou une vidéo seulement ; jamais celui d'un compte
      rendu, qui est le moment de la vidéo de sa séance) sur la prise de parole, la recherche, la chronologie et le
      profil d'un contributeur ;
    - le site écrit le moment et ouvre l'enregistrement à son début quand l'hébergeur le permet (YouTube `t=`,
      Vimeo `#t=…s`, fichier son ou vidéo `#t=`), pour le modérateur et sur les quatre pages publiques ;
  - **critères d'acceptation** :
    - 40 cas, WER calibré : sans objet sans transcription, ils partent avec elle (suivi de l'ADR-0031) ;
    - une source YouTube passe en relecture avec un motif explicite, sans erreur :
      `test_an_audio_or_a_video_is_never_read_and_waits_for_review` et
      `test_an_audio_or_video_contribution_waits_for_review_without_reading_the_page`, déjà là, et
      `test_a_recording_address_sent_as_a_text_is_refused_without_reading_it` ; de bout en bout,
      `a video is heard at its moment by a moderator, then published with it` (`frontend/tests/e2e/recording.spec.ts`) ;
  - **reste** :
    - la transcription (Voxtral, ou un modèle local) ;
    - arrêter le lecteur de pages devant un hébergeur d'enregistrements après une redirection ;
    - Dailymotion et SoundCloud au lien au moment ;
  - **en local** : rien à migrer ; `make worker` pour qu'une vidéo proposée passe en relecture.

### S23 · Assistant d'extraction des citations dans un article

> **Reportée à la couche LLM (ADR-0030, ADR-0031)** : l'attribution passe par un LLM. D'ici là, le contributeur recopie
> la citation, et S21 vérifie qu'elle figure mot pour mot dans l'article.

- **Tâches** : candidats par règles (« », verbes introducteurs) + attribution par LLM (sortie structurée) + **présence exacte obligatoire** + **citations directes uniquement** ; évaluation sur FRACAS (si l'accès est obtenu) ou sur 50 articles annotés ; l'interface propose, le contributeur choisit et confirme.
- **Critères d'acceptation** : précision ≥ 90 % sur les citations directes proposées ; aucune citation indirecte proposée comme citation.
- **Durée** : 8 h.

### S24 · Interface de contribution

- **Tâches** : assistant en 3 étapes (URL → passage ou horodatage → personne et contexte) ; affichage en direct des vérifications ; page « Mes contributions » ; règles de contribution en langage clair. Déplacé de S20 (ADR-0033) : profil public `GET /v1/users/{handle}`, `POST /v1/persons`, contributions dans l'export du compte, CGU qui ouvrent la contribution (nouvelle version et nouvelle acceptation, licence des contributions : point 16 de la checklist).
- **Critères d'acceptation** : test E2E de contribution valide jusqu'à `awaiting_review` ; messages d'échec compréhensibles (test des textes).
- **Durée** : 10 h.
- **Résultat (2026-12-18)** (ADR-0035, proposé ; aucune migration, aucune dépendance) :
  - **construit**, en quatre parties :
    - a (API) : un refus et un contrôle se disent par des mots fixes du contrat (`ProposalRefusal`,
      `PublicCheckCode`, énumérations du schéma OpenAPI) ; CGU du 18 décembre 2026 qui ouvrent les contributions
      (licence ODbL 1.0 de ce que le contributeur ajoute, ⚠️ à faire relire, point 16) : une contribution d'un
      compte qui ne les a pas acceptées reçoit 409 `terms_version`, `POST /v1/account/terms` les accepte ;
      `POST /v1/persons` garde une contribution `add_person` en attente (rien n'est écrit dans `person`, S25
      décidera ; une personne déjà présente par son QID → 409 avec `existing_id`) ; l'export du compte contient
      ses contributions ; `GET /v1/users/{handle}` (profil public : pseudonyme, mois d'inscription, nombre de
      prises de parole publiées et de celles que la modération a masquées, liste des publiées et recherchables ;
      le même 404 pour un pseudonyme inconnu, retiré, d'un robot ou d'un profil privé) ;
    - b (site) : `/contribuer` (la source, les mots, la personne, puis un récapitulatif ; une erreur 422 ramène à
      l'étape et au champ concernés ; un tweet n'a ni genre, ni date, ni moment ; l'audio et la vidéo demandent
      début et fin) ; `/compte/contributions` et `/compte/contributions/[id]` (relue toutes les 2 s tant que ses
      contrôles tournent ; retrait tant qu'elle attend) ; `/contribuer/personne` ; `/contribuer/regles`
      (`docs/contribuer.md`) ; `/contributeur/[handle]`, vers lequel mène le pseudonyme d'une personne sur un
      passage, une frise ou une prise de parole ; la case « Inclure les contributions non vérifiées » de la
      recherche ; le lien « Contribuer » de l'en-tête ;
    - c (bout en bout) : l'API de test sert des pages de journal fictives et lance les vérifications à la demande
      (`backend/tests/e2e_server.py`) ; trois parcours (`frontend/tests/e2e/contribution.spec.ts`) ;
    - d : documents (`03-architecture.md` §3.3.9, §3.5, §3.7.4 ; `confidentialite.md` ; `ops/dev.md`, « Depuis le
      site » ; CGU), ADR-0035.
  - **critères d'acceptation** :
    - contribution valide jusqu'à `awaiting_review` : `a valid contribution goes through the wizard to awaiting
      review` (e2e, des mots hors guillemets d'une page de journal) ; et jusqu'à la publication puis au profil :
      `a published contribution appears on the contributor's profile` ;
    - messages d'échec compréhensibles : chaque refus et chaque code de contrôle du schéma a son texte français,
      une phrase (`tests/unit/i18n/contribution-texts.test.ts`, qui lit les énumérations de
      `docs/schemas/openapi.json`) ; un refus s'affiche à son champ, à son étape (`contribution-wizard.test.tsx`,
      e2e `a refused proposal says why in plain words, at its field`) ;
    - rien de ce qui attend sur une page publique : `test_pending_never_public.py` couvre le profil et les
      personnes proposées ;
  - **revues** (schéma ; fuites et sécurité ; pages et accessibilité ; chaque constat vérifié dans le code, puis
    corrigé après un test qui échouait) : le journal de l'API écrivait le chemin de chaque requête, donc le
    pseudonyme de `GET /v1/users/{handle}` (et l'ancien pseudonyme d'un compte supprimé, par un vieux lien) : il
    écrit maintenant le modèle de la route, comme les métriques ; un formulaire de contribution disparaissait, avec
    ce qui était saisi, si la session n'était plus reconnue (401, ou réseau coupé au retour sur l'onglet) : il
    reste et dit de se reconnecter dans un nouvel onglet ; un second clic pendant l'ouverture de la page suivante
    envoyait la proposition deux fois ; un titre h3 sous le h1 ; un curseur périmé disait « ce contributeur
    n'existe pas » ; l'aide d'un refus invitait à renvoyer des mots déjà publiés. Schéma : rien de bloquant ;
  - **écarts** : une personne proposée attend S25 (pas de statut `proposed` dans `person`) ; le profil public ne
    montre ni ce qui attend ni ce qui a été refusé (le §3.7.4 d'origine les montrait) ; le suivi en direct relit
    la contribution toutes les 2 s (pas de flux d'événements) ; la case `public_profile` ne se règle pas encore (ni
    route, ni réglage dans « Mon compte ») ; S33 (ajout à la main par le mainteneur) passe par ces pages ;
  - **en local** : rien à migrer ; `make seed` (le worker publie au nom de `bot:registry`) ; le compte du
    mainteneur accepte les nouvelles CGU à sa prochaine contribution ; `make worker` pour que les propositions
    soient vérifiées.

### S25 · File de modération (administrateurs et modérateurs de confiance)

- **Prérequis** : S15 (modération en ligne de commande), S19 (comptes et rôles), S21 (contributions retenues, copies
  privées des pages), S24 (personnes proposées).
- **Tâches** : file unifiée (contributions en attente, signalements, retours de classement) ; décisions motivées ; notification au contributeur (exposé des motifs) ; recours interne (contestation simple).
- **Suite de S21** (ADR-0034, « Suivi ») : relire les contributions que les vérifications retiennent. Sans S25, rien ne
  les publie : en local (un compte nouveau), seuls des mots trouvés tels quels (entre guillemets, ou sur la page d'un
  éditeur officiel ou parlementaire) et le tweet d'un compte de `x_accounts` sont publiés seuls. Sont retenus, entre
  autres : des mots hors guillemets ou sur une page lue en partie, une page illisible ou réservée aux abonnés (d'un
  compte nouveau ; celle d'un compte régulier est publiée non vérifiable, ADR-0034 point 5), le tweet d'un compte
  non vérifié, des mots qu'un tweet cite, un recouvrement d'un autre propos, et toute contribution audio ou vidéo
  tant que S22 n'est pas branchée (ADR-0031). Le relecteur voit les contrôles et la copie
  privée de la page (`contribution_evidence`, avec son jeu de caractères) ; une approbation relance `verify_entry` sur
  cette copie et écrit par l'`EntryWriter` ; elle est refusée pour un recouvrement d'un propos retiré pour motif légal.
- **Suite de S24** (ADR-0035) : décider les personnes proposées (`add_person`, en attente) : accepter ou refuser, avec
  un motif. ⚠️ À trancher dans le plan : aujourd'hui une personne n'entre que par `persons.yaml` et `registry sync` ;
  une acceptation passe-t-elle par une ligne ajoutée au registre (relue comme du code), ou par une écriture dans
  `person` avec le contrôle Wikidata de `registry sync` ? Aussi, plus petit : le réglage « profil public » dans « Mon
  compte » (`public_profile` existe, aucune route ne le change).
- **Suite de S19** : les routes de modération authentifiées (rôle `moderator`, `Origin` vérifiée) ; la modération
  n'est aujourd'hui qu'en ligne de commande (S15). La file du site s'en sert ; les commandes restent.
- **Suite de S20** : une entrée d'import aux mots inchangés dont seule la source change, et que ses vérifications retiendraient (éditeur inconnu du registre), n'est aujourd'hui mise dans aucune file : la source reste telle quelle et le rapport dit « inchangé ». La mettre dans la file comme une correction à relire.
- **Critères d'acceptation** : chaque décision produit une `moderation_action` complète et une notification ; un recours rouvre l'élément ; une contribution retenue approuvée est publiée par le même chemin que les vérifications (test de bout en bout : retenue → approuvée → visible), et une approbation qui recouvrirait un propos retiré pour motif légal est refusée ; une personne acceptée devient cherchable, une personne refusée ne l'est jamais.
- **Durée** : 16 h (8 h prévues avant que S21 et S24 lui confient leurs suites).
- **Avancement** (plan approuvé le 2026-12-19, ADR-0036) : trois parties, chacune verte et poussée à part.
  - **S25a (faite le 2026-12-19)** : la file des contributions retenues sur le site (`/moderation`), la relecture de
    la copie gardée, l'approbation (les mots de la page, ou ceux du contributeur avec les attestations demandées ;
    `human_verified`, par l'`EntryWriter`) et le refus, avec les deux motifs ; chaque décision écrit sa
    `moderation_action` et son audit, puis part par courriel (`moderation notify-pending` chaque jour) ; le
    contributeur lit la décision sur sa page et peut retirer une proposition qui attend un relecteur ; les comptes de
    modération ont une adresse et ne contribuent pas ; une copie refusée reste six mois. Critères couverts : décision
    complète et notifiée ; retenue → approuvée → visible (e2e `moderation-queue.spec.ts`) ; recouvrement d'un propos
    retiré pour motif légal refusé.
  - **S25b (faite le 2026-12-20)** : les personnes proposées décidées sur le site (`/moderation`, section
    « Personnes proposées » ; `/moderation/personne/[id]`) : l'élément Wikidata lu au moment de décider, accepté
    seulement pour un être humain (P31 = Q5), sous un de ses libellés, avec le type choisi ; la personne est écrite
    dans `person` (couche `community`, base `moderator_decision`, sans alias d'attribution ni compte X vérifié) par le
    constructeur de `registry sync`, qui l'adopte ensuite si `persons.yaml` la nomme ; un refus n'écrit rien ; la
    décision part par courriel, avec le lien de la personne ajoutée ; le réglage « profil public » dans « Mon
    compte » (`POST /v1/account/profile`). Critère couvert : une personne acceptée devient cherchable, une refusée
    jamais (`test_decide_persons.py`, e2e `moderation-person.spec.ts`).
  - **S25c (faite le 2026-12-22, en deux poussées : S25c-1 le 2026-12-21, S25c-2 le 2026-12-22)** : le recours
    (une fois, dans les six mois, contre une décision prise par une personne ; il rouvre une contribution ou une
    personne refusée, met le masquage d'un propos dans la liste des recours ; la réponse est définitive ; ni un
    retrait pour raison légale ni un refus automatique ne se contestent sur le site) ; les décisions sur un propos
    par un seul cas d'usage (site et ligne de commande), qui closent tous ses signalements ouverts et préviennent le
    contributeur et chaque signalant ; les signalements lus et décidés sur le site (`/moderation/signalements`) ; les
    retours de classement relus une fois (`/moderation/retours` : gardés, ou sans suite et leur commentaire effacé) ;
    le nombre de ce qui attend dans chaque section (`GET /v1/moderation/queue`) ; l'export (décisions et recours) ;
    les CGU du 22 décembre 2026 (recours, suite des signalements), la page de contact (#contester) et la politique
    de confidentialité, pour une seule nouvelle acceptation. Critères couverts : chaque décision écrit une
    `moderation_action` complète et sa notification
    (`test_api_moderation.py::test_every_kind_of_decision_writes_one_complete_action_and_its_notification`) ; un
    recours rouvre l'élément (`test_appeals.py`, e2e `moderation-report.spec.ts`).
  - Déplacé (rien d'abandonné) : `relabel` après S08b ; `correct_attribution` en V3 ; le droit de réponse reste en
    ligne de commande ; les éléments retenus d'un import et la « suite de S20 » vont à S37, puis à S35 (décision
    du mainteneur du 2026-12-22, à l'ouverture de S37 : S37 ne relit que les lots déposés sur le site).

### S37 · Jeux de données de la communauté : par un adaptateur ou par un fichier (ADR-0031)

- **Objectif** : un membre de la communauté apporte un grand jeu de données (par exemple les débats du Sénat ou du
  Parlement européen), converti au format `paroles.statement/1`, par l'une de deux voies, sans contourner la vérification
  ni la modération.
- **Prérequis** : S19, S20, S21, S25.
- **Tâches** :
  - **Voie A, adaptateur** : `CONTRIBUTING.md` explique comment proposer un adaptateur (`adapters/sources/<source>.py`,
    fixture courte avec son README et sa licence, tests, aucune écriture en base, compte robot `bot:<source>`) ; un modèle
    d'adaptateur et sa liste de contrôle de relecture ; le mainteneur lance l'import (`paroles import … --as bot:<source>`).
  - **Voie B, fichier déposé** : rôle `importer` donné par un administrateur (`paroles admin add-importer HANDLE`) ; page
    de dépôt (JSON Lines `paroles.statement/1`, taille plafonnée par un réglage, plus bas que pour le mainteneur) ;
    validation complète avec le code de `paroles import` et rapport affiché (ligne, champ, raison) ; licence déclarée
    parmi les valeurs connues ; un **lot** (une contribution `import_batch` qui porte N entrées) en `awaiting_review` ;
    un échantillon tiré au hasard (réglage, par exemple 20 entrées) passe la vérification de S21 et son résultat s'affiche
    au modérateur ; le modérateur accepte ou refuse le lot entier, avec ses motifs (S25) ; rien n'est public avant ; un
    lot accepté se retire en entier (révisions avec une raison publique fixe) ; contributeur et licence sur chaque prise
    de parole du lot.
  - Le fichier n'est gardé que le temps du traitement (pas de stockage public des fichiers déposés).
- **Fichiers** : `CONTRIBUTING.md`, `docs/11-format-entree.md` (les deux voies), `api/…` (dépôt), `application/…`
  (lot, échantillon), `cli/admin.py`, migration (type `import_batch`, rôle), `frontend/src/app/…` (page de dépôt, rapport).
- **Critères d'acceptation** :
  - un fichier valide déposé par un `importer` crée un lot en attente : aucune de ses prises de parole n'apparaît dans
    une route publique avant l'acceptation (test sur toutes les routes de lecture) ;
  - un fichier avec une seule erreur est refusé en entier, avec le rapport ; un compte sans le rôle `importer` est refusé ;
  - un lot accepté est trouvé par la recherche ; un lot retiré disparaît de partout, avec ses révisions ;
  - un échantillon qui contient une citation contredite par sa source est signalé en tête de la fiche du lot ;
  - un adaptateur d'exemple suit la voie A de bout en bout (fixture, tests, import).
- **Tests** : rôle et taille (unitaire) ; lot en attente jamais public (intégration, toutes les routes) ; refus en
  entier ; échantillon reproductible (graine enregistrée) ; acceptation puis recherche ; retrait du lot ; e2e du dépôt.
- **Risques** : erreur systématique à grande échelle (seul l'échantillon est vérifié) ; licences incompatibles (point 16
  de la checklist juridique) ; taille des lots et temps de vectorisation.
- **Durée** : 10 h.
- **Avancement** (ADR-0037) : en deux parties.
  - **S37a, voie B, faite le 2026-12-23** : rôle `importer` (`paroles admin add-importer|remove-importer`) ; dépôt
    sur `/importer` (`POST /v1/imports?licence=…`, octets JSON Lines, 4 Mio et 5 000 lignes au plus, une erreur refuse
    tout le fichier avec un rapport en mots) ; un lot `import_batch` dont le travailleur tire et relit un échantillon
    de 20 lignes (`batch_sample`, jamais montré à l'importateur) ; la fiche du lot à `/moderation/lot/[id]` (lignes
    contredites en tête) ; acceptation en une transaction (niveau « Vérifiée sur un échantillon »), refus, retrait
    d'un lot accepté, recours, rétablissement ; CGU du 23 décembre 2026. Critères couverts : rien de public avant
    l'acceptation (`test_pending_never_public.py`, toutes les routes de lecture) ; refus en entier
    (`test_import_batches.py`) ; compte sans le rôle refusé (`test_api_imports.py`) ; acceptation puis recherche et
    retrait (`test_batch_desk.py`) ; échantillon reproductible (`test_import_batch.py`) ; ligne contredite en tête de
    la fiche (`moderation-batch.test.tsx`, e2e `import-batch.spec.ts`).
  - **S37b, voie A, faite le 2026-12-23** (ADR-0038) : un contrat d'`import-linter` interdit à un adaptateur de
    source d'importer la base ; `paroles admin add-bot bot:<source>` crée le compte robot d'une nouvelle source ;
    l'adaptateur `exemple` (une source inventée, un tableau CSV), modèle à copier, avec sa fixture et son README ;
    le guide et la liste de contrôle de la relecture (`docs/11-format-entree.md` §11.10, modèle de _pull request_) ;
    `CONTRIBUTING.md` (« Apporter un jeu de données », « Certificat d'origine ») ; DCO exigé sur les _pull requests_
    extérieures (`scripts/check-dco.sh`, job `dco`). Critère couvert : l'adaptateur d'exemple suit la voie A de bout
    en bout (`test_adapt_exemple_then_import_as_its_bot_twice` : `add-bot`, `adapt`, puis `import` deux fois sous
    `bot:exemple`).
  - Déplacé à S35, fait en S35b : les éléments retenus d'un import du mainteneur et la « suite de S20 ».

**Prompt Claude Code :**
```
Read CLAUDE.md, ADR-0009, ADR-0011, ADR-0031, docs/11-format-entree.md, the code of `paroles import` and S20 to S25.
Goal: community datasets, two routes.
Route A: CONTRIBUTING.md and a template for an adapter proposed by pull request (adapters/sources/<source>.py, short
fixture with README and licence, tests, never a database write); the maintainer runs it as bot:<source>.
Route B: an account with the importer role (granted by an admin command) uploads a paroles.statement/1 JSONL file;
it is validated in full with the import code (report shown), becomes one import_batch contribution awaiting review,
a seeded random sample runs the S21 checks, and a moderator accepts or refuses the whole batch with facts and ground.
Nothing is public before acceptance; an accepted batch can be withdrawn as a whole through revisions. The uploaded
file is not kept after processing. Tests first, including a test over every public read route.
```

*(Prompts S22 à S25 : même structure que les précédents. Génère-les avec la skill `/step S22` qui lit cette fiche et produit le prompt détaillé ; ou adapte le modèle de S21.)*

---

## V3 : validation communautaire

### S26 · Votes de relecture et algorithme de pont

- **Tâches** : `POST /v1/contributions/{id}/votes` (utile / pas utile + motifs) ; tâche nocturne `scoring_run` ; implémentation du noyau de factorisation (`r̂ = μ + i_u + i_n + f_u·f_n`, régularisation des ordonnées plus forte que celle des facteurs, comme dans la documentation de X) ; seuils de statut ; **test « golden »** contre le scorer open source de X sur un jeu synthétique ; démarrage à froid (relecteurs fondateurs, N minimum de votes).
- **Critères d'acceptation** : sur un jeu synthétique à deux camps, une contribution approuvée par un seul camp n'est **pas** validée, et une contribution approuvée par les deux l'est ; corrélation de Spearman ≥ 0,9 avec le scorer de référence sur le jeu synthétique.
- **Durée** : 14 h.

**Prompt Claude Code :**
```
Read CLAUDE.md, docs/02-tech-study.md §2.10 and the Community Notes ranking documentation
(https://communitynotes.x.com/guide/en/under-the-hood/ranking-notes — fetch it).
Goal: bridging-based validation of contributions.
- community/bridging.py: 1-D matrix factorization r_hat = mu + i_u + i_n + f_u*f_n trained by full-batch gradient descent (PyTorch, CPU),
  with intercept regularization stronger than factor regularization (cite the doc values; make them settings), deterministic seeds.
  Status rules from intercept thresholds; minimum ratings per contribution before the algorithm can decide; founders' bootstrap mode.
- Synthetic data generator: two polarized rater camps + neutral raters, contributions of types {bridging, camp-A-only, camp-B-only, bad}.
- Golden test: compare our intercepts to the reference scorer from github.com/twitter/communitynotes run on the same synthetic data
  (script in scripts/golden_cn.py, run manually, store expected output as fixture); Spearman >= 0.9.
- Nightly scoring_run task writing rater_factor/contribution_score; contributions move to published/rejected accordingly.
```

### S27 · Réputation et privilèges

- **Tâches** : score des contributeurs (acceptées et rejetées, pondérées par l'impact), *helpfulness* des évaluateurs (accord avec le statut final, comme dans CN), privilèges par palier (contribuer, relire, signaler en priorité, modérer) ; décroissance ; transparence (« pourquoi j'ai ce niveau »).
- **Critères d'acceptation** : la simulation de 1 000 utilisateurs synthétiques montre qu'un groupe coordonné ne peut pas atteindre le palier « modérer » en moins de X jours sans votes approuvés transversalement.
- **Durée** : 8 h.

### S28 · Anti-abus et campagnes coordonnées

- **Tâches** : signaux (comptes créés en rafale, votes corrélés, même ASN/empreinte, temps de vote trop court) ; quarantaine des votes suspects (exclus du scoring, pas de bannissement automatique) ; tableau de bord ; limitation de débit adaptative.
- **Critères d'acceptation** : la simulation d'une campagne de 50 faux comptes ne change le statut d'aucune contribution.
- **Durée** : 10 h.

### S29 · Droit de réponse complet et vérification d'identité

- **Tâches** : parcours pour les personnes concernées ou leurs équipes (vérification via un e-mail institutionnel, un courrier signé ou un compte officiel) ; publication de la réponse à côté du contenu ; délais suivis ; journal.
- **Durée** : 6 h.

*(Prompts S27 à S29 : générer avec `/step`.)*

---

## V2.5 · Ouverture internationale (après la V2)

### S30 · Premier pays supplémentaire et sous-ensemble d'évaluation multilingue
- **Objectif** : prouver que l'ajout d'un pays ne touche que des adaptateurs.
- **Tâches** : adaptateur ParlaMint (TEI) ou Hansard ; FTS par langue ; détection de langue ; 60 triplets d'évaluation dans la nouvelle langue (dont 20 « hypothèse en français, passage dans l'autre langue ») ; affichage en langue d'origine + traduction marquée.
- **Critères d'acceptation** : aucun fichier modifié hors `adapters/sources/<pays>/`, `publishers.yaml`, la config FTS et les évals ; F1 de position dans la nouvelle langue à moins de 0,05 du français, sinon analyse documentée.
- **Durée** : 12 h.

## Suivi

- [x] S00 · [x] S01 · [x] S02 · [x] S03 · [x] S04 · [x] S06
- [x] S07 · [x] S08a (outillage) · [x] S09 (code ; mesures à S08b) · [x] S10 (code ; cassette à la clé Mistral, mesures à S08b) · [x] S11 (code ; latence à mesurer à S17 avec la clé)
- Revue du backend, avant S12 : [x] R01 · [x] R02 · [x] R03 · [x] R04 · [x] R05 · [ ] R06 (reporté par le mainteneur le 2026-12-09 : la partie sans appel payant est faite, le reste attend, `docs/ops/eval-stance.md` §5 ; S12 avance sans lui ; reporté à la couche LLM le 2026-12-15, ADR-0030)
- [x] S12 (code ; `EventSource` et shadcn/ui écartés, ADR-0023) · [x] S13 (code ; le critère « archive en deux clics » n'est prouvé que sur des données fictives : aucune source réelle n'a d'archive avant S21 ; mesures de la méthodologie à S08b ; ADR-0024) · [x] R16 · [x] S14 (code ; le critère « F1 micro ≥ 0,75 » n'est pas démontré : l'échantillon `topics_v1` est annoté à S08b ; liste de 28 thèmes à relire, seuil 0,55 provisoire, arbitre Mistral jamais appelé ; ADR-0025 et ADR-0026)
- Revue du backend, avant S08b : [x] R09 (base reconstruite le 2026-12-09 : 2 436 prises de parole, 5 083 passages, `docs/ops/dev.md`) · [x] R11 · [x] R12 (22 hypothèses sur 78 sans résultat plein texte au lieu de 60, inchangé après R09 ; le critère se compte sur les 64 attendues dans le corpus : 12, décision du mainteneur du 2026-12-09, ADR-0022) · [x] R13 (pool à 20 : 1 729 candidats au lieu de 936 sur la base reconstruite après R09 ; révision d'ADR-0016)
- Revue du backend, sous condition : [ ] R08 (si les mesures de R06 montrent une cible de latence manquée) · [ ] R10 (si l'adaptateur change après l'annotation)
- [x] S15 · [x] R07 · [x] R14 · [x] R15 (`docs/legal/retention.md` à jour le 2026-12-09 ; purge quotidienne en production depuis S17) · [x] S16 (code fait le 2026-12-10 ; restent à vérifier sur le serveur, S17b : l'erreur dans GlitchTip, le compte Langfuse, la note Observatory) · [x] S17a (code fait le 2026-12-15, ADR-0029)
- Recentrage (ADR-0030, ADR-0031), dans cet ordre : [x] S32 (recherche sans LLM, NLI ; code fait le 2026-12-16) · [x] S19 (comptes par lien envoyé par courriel ; fait le 2026-12-16) · [x] S20 (API de contribution, rien publié avant S21 ; fait le 2026-12-17) · [x] S21 (vérification des textes et des tweets ; fait le 2026-12-18 ; Wayback reportée à S17b ; ADR-0034) · [x] S24 (interface de contribution, absorbe S33 ; fait le 2026-12-18 ; ADR-0035) · [x] S25 (en trois parties, ADR-0036 : S25a, les contributions retenues décidées sur le site, faite le 2026-12-19 ; S25b, personnes proposées et profil public, faite le 2026-12-20 ; S25c, recours, signalements et retours de classement sur le site, faite le 2026-12-22) · [x] S37 (jeux de données de la communauté, en deux parties : S37a, la voie B, un fichier déposé sur le site et décidé en entier, faite le 2026-12-23, ADR-0037 ; S37b, la voie A, un adaptateur proposé par _pull request_ et des commits signés, faite le 2026-12-23, ADR-0038) · [x] S22 (relecture humaine tant que la transcription n'est pas branchée ; faite le 2026-12-24, ADR-0039 ; la transcription reste à brancher) · [x] S35 (autres législatures, en deux parties : S35a, les données de la 16ᵉ et de la 15ᵉ, faite le 2026-12-25, ADR-0040 ; S35b, les éléments retenus d'un import décidés sur le site, faite le 2026-12-25, ADR-0041) · [x] S36 (refonte, en deux parties, ADR-0042 : S36a, le style, l'accueil et l'annuaire ; S36b, le résultat, le profil et la prise de parole ; faites le 2026-12-25)
- Puis : [ ] S08b (annotation, puis mesures du NLI, de S09 et de S14) · [ ] S17b (le serveur, avec le mainteneur) · [ ] checklist juridique · [ ] S18 → **Démo MVP**
- Couche LLM, après un produit qui marche : R06 et R08 (ci-dessus) · [ ] synthèse rallumée · [ ] Mistral comparé au NLI sur le même split · [ ] S23
- **V2** : S19 à S25 et S37 sont dans la liste du recentrage ci-dessus (ADR-0031) ; S33 et S34 y sont absorbées
- [ ] S26 … S29 → **V3**
- [ ] S30 → **international**
- [ ] S05 · [ ] S31 → **sources après le MVP** (ADR-0011)
