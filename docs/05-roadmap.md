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

### Vue d'ensemble et calendrier indicatif

| Phase | Étapes | Effort | Semaines (15 h/sem.) |
|---|---|---|---|
| 0. Fondations | S00 à S02 | ~18 h | 1 à 2 |
| 1. Format d'entrée et jeu de départ | S03, S04, S06 | ~22 h | 3 à 4 |
| 2. Recherche et ML | S07 à S11 | ~50 h (dont ~15 h d'annotation) | 6 à 9 |
| 3. Interface | S12 à S14 | ~28 h | 10 à 11 |
| 4. Mise en ligne du MVP | S15 à S18 | ~20 h | 12 à 13 (+ marge → **démo vers la semaine 16**) |
| Sources (après le MVP, ADR-0011) | S05 (audio), S31 (vie-publique) | ~24 h | selon les priorités ; S31 attend un accès de la DILA |
| V2. Contribution et vérification automatique | S19 à S25 | ~60 h | +4 à 5 |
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
    - S12 : `stance_feedback.stance_judgment_id` n'est pas en cascade : un jugement qui a reçu un retour bloquera la resegmentation de sa prise de parole ; à trancher avec le bouton « Ce classement me semble faux » ;
    - S16 : Langfuse pour chaque appel LLM ; tableau de bord et alerte à 80 % sur `llm_usage`.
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
    - **S16** : droits étroits de la purge (`purge_fingerprints`, suppression des `claim_query`) ; un plafond en mémoire des recherches simultanées d'un même client (le premier compte ne les arrête pas) ;
    - **S17** : `--proxy-headers --forwarded-allow-ips` derrière Caddy ; l'extra `ml` et les poids des modèles dans l'image (sans eux, la recherche répond 503) ;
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

## Phase 3 : interface

### S12 · Frontend : base et page de recherche

- **Objectif** : choisir une personne, saisir une hypothèse, voir les colonnes **« Pour » | « Contre »** côte à côte, plus « Nuancé » en dessous, la **synthèse** et la **conclusion chiffrée** (ADR-0010).
- **Prérequis** : S11.
- **Tâches** : client API généré ; mise en page, accessibilité (RGAA/WCAG AA) ; sélecteur de personne (autocomplétion) ; formulaire de saisie de l'hypothèse ; consommation du SSE ; carte de passage (extrait, span surligné, date, média, niveau de confiance, lien source horodaté, « voir le contexte ») ; bloc conclusion (pourcentage, nombre de passages par colonne, lien vers la formule) ; bloc synthèse (chaque phrase avec ses renvois aux passages) ; bandeau méthodologique permanent ; boutons « Ce classement me semble faux » et « Signaler ».
- **Critères d'acceptation** : les deux colonnes sont toujours rendues, même vides (« Aucun passage trouvé dans les sources couvertes »), avec la même largeur ; chaque renvoi de la synthèse mène au passage cité ; test E2E Playwright du parcours ; Lighthouse accessibilité ≥ 95.
- **Tests** : composants (colonnes vides, ordre stable, conclusion, renvois de la synthèse), E2E.
- **Durée** : 10 h.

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

### S15 · Signalements, droit de réponse et pages légales (minimum avant la mise en ligne)

- **Tâches** : formulaire de notification DSA (catégories, explication motivée, nom et e-mail si requis, déclaration de bonne foi) ; accusé de réception par e-mail ; file d'administration ; `moderation_action` avec exposé des motifs ; masquage conservatoire en un clic ; formulaire de droit de réponse ; pages Mentions légales, Confidentialité, CGU, Point de contact (DSA), Méthodologie ; journal d'audit.
- **Critères d'acceptation** : un signalement crée `report` + accusé de réception + entrée d'audit ; une action de modération exige un motif ; le contenu masqué disparaît de la recherche immédiatement (test).
- **Durée** : 5 h. **Faire relire les textes par un juriste** (voir `08-legal-checklist.md`).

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
- **Repris de S10** (ADR-0017) : Langfuse, reporté de S10 (l'ancienne API d'ingestion de Langfuse Cloud est refusée depuis le 16 novembre 2026 : passer par l'API actuelle, et justifier toute dépendance) ; le journal des coûts existe déjà (table `llm_usage`, une ligne par appel payé) : le tableau de bord et l'alerte à 80 % le lisent.
- **Critères d'acceptation** : une erreur volontaire apparaît dans GlitchTip avec l'identifiant de requête ; le budget LLM simulé à 80 % déclenche l'alerte ; Mozilla Observatory ≥ B+.
- **Durée** : 4 h.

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

- **Tâches** : Dockerfiles multi-étapes ; `docker-compose.prod.yml` + Caddyfile ; service `migrate` ; sauvegardes `pg_dump` chiffrées (age) vers le stockage objet, avec rotation et **test de restauration** ; `deploy.yml` ; **`make demo`** : télécharge le dump de démo (3 personnes, vecteurs précalculés) depuis une release GitHub et lance tout, sans clé API (classifieur rejoué depuis des cassettes ou classifieur NLI).
- **Critères d'acceptation** : sur une machine vierge, `git clone && make demo` mène à une recherche fonctionnelle en moins de 10 min ; un tag `v0.1.0` déploie sur le VPS ; la restauration d'une sauvegarde est testée et documentée (`docs/ops/restore.md`).
- **Durée** : 6 h.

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

- **Prérequis** : S08b (annotation) et les mesures reportées de S09, S10 et S14.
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

> Politique de publication : ADR-0009 et `03-architecture.md` §3.7. La vérification **étiquette** (auto_verified, quote_found_unrated_source, unverifiable) et **ne bloque que les contradictions**. Ajouter à S20 : `POST /v1/persons` (ajout par QID Wikidata, statut `proposed` sans QID), profil public `GET /v1/users/{handle}`, interrupteur « Inclure les contributions non vérifiées » dans la recherche (S24).

> Avant de démarrer : **ouvrir l'ADR d'authentification** et **faire valider le parcours de contribution par un juriste** (statut d'hébergeur, modération a priori des contenus en attente).

### S19 · Comptes et authentification

- **Objectif** : comptes contributeurs (e-mail avec lien magique + OAuth GitHub), rôles, suppression de compte RGPD.
- **Tâches** : ADR auth (FastAPI Users ou autre, à réévaluer) ; port `AuthService` ; sessions par cookie `HttpOnly` et `SameSite=Lax` ; vérification de l'e-mail ; e-mail chiffré ; export et suppression de compte ; CGU acceptées et versionnées ; anti-abus à l'inscription (limitation de débit, captcha respectueux de la vie privée ⚠️ type ALTCHA ou Friendly Captcha).
- **Critères d'acceptation** : inscription, connexion et déconnexion testées en E2E ; suppression de compte = anonymisation du contributeur (les contributions restent sous `deleted-user-xxxx`, conformément aux CGU) ; aucun e-mail en clair en base.
- **Durée** : 8 h.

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

- **Tâches** : `Fetcher` (httpx, respect de robots.txt, limitation par domaine, User-Agent explicite) ; extraction trafilatura ; normalisation ; RapidFuzz avec seuils 95 / 85 ; contrôle de liste blanche des éditeurs ; détection de doublon (empreinte de la citation normalisée + trigrammes) ; archive Wayback (SPN2, file d'attente, ralentissement progressif) ; instantané interne privé (HTML gzip + SHA-256) ; jeu d'évaluation de vérification (100 cas : vrais, altérés, paraphrases, hors page) ; seuils calibrés et ADR.
- **Critères d'acceptation** : sur le jeu de vérification, faux positifs (citation altérée vérifiée) ≤ 1 %, rappel des vraies citations ≥ 90 % ; une erreur 429 du Wayback ne bloque pas la vérification (archive `pending`, nouvelle tentative).
- **Durée** : 10 h.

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

- **Tâches** : récupération du segment [début − 20 s ; fin + 20 s] (côté **poste local ou worker selon la source** : les podcasts passent par le serveur, YouTube reste en local ou en file manuelle) ; transcription Voxtral ; alignement de la citation soumise sur la transcription (WER sur la meilleure fenêtre glissante) ; contrôle de liste blanche AV ; seuils ; affichage du diff au relecteur.
- **Critères d'acceptation** : sur 40 cas (vrais, altérés, mauvais horodatage), WER de seuil calibré, faux positifs ≤ 2 % ; une source YouTube non récupérable côté serveur passe en `needs_review` avec un motif explicite, sans erreur.
- **Durée** : 8 h.

### S23 · Assistant d'extraction des citations dans un article

- **Tâches** : candidats par règles (« », verbes introducteurs) + attribution par LLM (sortie structurée) + **présence exacte obligatoire** + **citations directes uniquement** ; évaluation sur FRACAS (si l'accès est obtenu) ou sur 50 articles annotés ; l'interface propose, le contributeur choisit et confirme.
- **Critères d'acceptation** : précision ≥ 90 % sur les citations directes proposées ; aucune citation indirecte proposée comme citation.
- **Durée** : 8 h.

### S24 · Interface de contribution

- **Tâches** : assistant en 3 étapes (URL → passage ou horodatage → personne et contexte) ; affichage en direct des vérifications ; page « Mes contributions » ; règles de contribution en langage clair.
- **Critères d'acceptation** : test E2E de contribution valide jusqu'à `awaiting_review` ; messages d'échec compréhensibles (test des textes).
- **Durée** : 10 h.

### S25 · File de modération (administrateurs et modérateurs de confiance)

- **Tâches** : file unifiée (contributions en attente, signalements, retours de classement) ; décisions motivées ; notification au contributeur (exposé des motifs) ; recours interne (contestation simple).
- **Critères d'acceptation** : chaque décision produit une `moderation_action` complète et une notification ; un recours rouvre l'élément.
- **Durée** : 8 h.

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
- [ ] S12 · [ ] S13 · [ ] S14
- [ ] S15 · [ ] S16 · [ ] S17 · [ ] S08b (annotation, puis mesures de S09, S10, S14) · [ ] S18 → **Démo MVP**
- [ ] S19 … S25 → **V2**
- [ ] S26 … S29 → **V3**
- [ ] S30 → **international**
- [ ] S05 · [ ] S31 → **sources après le MVP** (ADR-0011)
