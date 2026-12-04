# Passation : changement de poste (4 décembre 2026)

Note de reprise écrite au moment de changer d'ordinateur. Elle résume l'état du projet et les trois conversations
Claude Code qui étaient ouvertes sur l'ancien poste. Ces conversations ne suivent pas le dépôt : cette note les remplace.
Une nouvelle session Claude peut la lire pour reprendre le fil.

> **Reprise faite le 4 décembre 2026, sur un Mac** (et non sur un nouveau poste Windows comme prévu au §5).
> - Dépôt dans `~/Code/kiadi`, branche `phase1` récupérée ; dépendances installées ; Postgres lancé dans Docker.
>   Le jeu de départ n'est pas encore reconstruit sur ce poste (`data/raw/` et `data/seed/` absents).
> - Au §5, les étapes 1, 2 et 8 sont propres à Windows. Sur le Mac, l'installation et la reconstruction du jeu de
>   départ sont décrites dans [`dev.md`](dev.md) (étape 6 du §5 reprise telle quelle).
> - Les conversations et la mémoire Claude de l'ancien poste n'ont pas été copiées : cette note en tient lieu.
> - Windows n'est plus pris en charge (même jour) : `docs/ops/windows.md` et `scripts/setup-windows.ps1` sont supprimés.
> - Prérequis de S06 (même jour) : les 50 phrases difficiles sont écrites (synthétiques,
>   `backend/tests/fixtures/sentences/sentences_fr.txt`) ; S06 se passe de file de tâches (voir la roadmap).
> - Plus de branches (même jour) : `phase1` a été intégrée à `main` par avance rapide, sans pull request, puis supprimée.
>   Tout se fait désormais sur `main` (roadmap §5.0). Les mentions de `phase1` et de sa pull request ci-dessous sont caduques.
> - Jeu de départ reconstruit sur le Mac (même jour) : 1 948 prises de parole pour 17 personnes (archive plus récente).
> - Le reste de la note décrit l'état au moment du départ de l'ancien poste ; il n'est pas réécrit.

## 1. L'état en une minute

- **Branche de travail : `phase1`**, poussée sur `origin/phase1`. Elle a 26 commits d'avance sur `main`, plus cette note.
  `main` contient la phase 0, fusionnée par la pull request #1.
- **La pull request `phase1` → `main` n'existe pas encore** (pas de GitHub CLI sur l'ancien poste) :
  <https://github.com/Geriogerg/kiadi/compare/main...phase1?expand=1>
- **Avancement** (`docs/05-roadmap.md`, section « Suivi ») : S00 à S04 faits. Prochaine étape : **S06**, découpage en
  passages, la dernière de la phase 1. Ensuite la phase 2 : recherche, classification pour / contre, conclusion en %.
- **Dernières vérifications**, le 3 décembre sur le code de S04 : `make lint` vert, `make test` 532 passés,
  `make test-int` 686 passés. Les commits suivants ne touchent que la documentation.
- **Base de dev de l'ancien poste :** 1 936 déclarations de 17 personnes (jeu `an-17`), toutes publiques et `official`,
  aucun passage. Elle ne suit pas : la reconstruire (§5).

## 2. Décisions prises depuis la phase 0

- **ADR-0010**
  - TDD obligatoire : test rouge, puis code minimal, puis vert, dans le même tour.
    Inscrit dans `/step`, CLAUDE.md et `docs/04-quality.md` §4.4.
  - Un résultat montre les colonnes Pour et Contre, une synthèse sourcée et une conclusion en % calculée par le code,
    jamais par le LLM.
  - La neutralité politique est reportée. Les familles politiques sont retirées du registre (les mêmes 30 personnes,
    sans gauche / droite), ainsi que la grille d'équilibre et le subagent `neutrality-reviewer`.
- **ADR-0011** (accepté)
  - Un seul format d'entrée, `paroles.statement/1` (`docs/11-format-entree.md`, schéma `docs/schemas/statement-1.json`).
    Toute source est un adaptateur qui produit ce format ; il n'écrit jamais en base.
  - Le jeu de départ est réel : Assemblée nationale, 17e législature.
  - L'import en masse est réservé au mainteneur jusqu'à la V2.
  - Pas de site public avant la checklist juridique ; seulement un staging protégé par mot de passe.
  - L'audio (S05) et vie-publique (S31) passent après le MVP.
- **Corrections issues de la rétro de la phase 0**
  - `passage.is_searchable` = public **et** non `unverifiable` (option A, migration 0007).
  - `speaker_attribution` a un historique de révisions, comme les autres entités versionnées.
  - Les lectures publiques n'affichent que les déclarations des personnes actives.
  - Un test vérifie que les colonnes calculées de la base correspondent aux modèles.

## 3. Les trois conversations ouvertes

| | Titre dans Claude Code | Période | Identifiant (pour `claude --resume`) |
|---|---|---|---|
| A | Phase 1 orientation and data survey | 2 déc., 01 h 23 → 10 h 46 | `7194cf16-abae-4bef-b359-e125a59226c9` |
| B | Pre-development questions and alignment | 2 déc., 11 h 38 → 14 h 00 | `01d976ad-d3c2-4d6d-a1cc-e7cbd6a515da` |
| C | Retro skill for branch or phase review | 2 déc., 11 h 17 → 3 déc., 16 h 14 | `b9bd1d97-b68c-4f9e-b435-21d12563ae57` |

Les deux conversations plus anciennes sont terminées : la mise en place de la phase 0 (`f5cc79bf-…`, 1er et 2 déc.,
fusionnée dans `main` par la PR #1) et le réglage des hooks (`0d5e57e4-…`, 1er déc.).

### A. Orientation de la phase 1 (session 1.0)

**Demande :** une orientation en lecture seule.
- Les conflits entre les anciens prompts S03–S06 et le code actuel.
- Le vrai schéma des données vie-publique et Assemblée nationale.
- Les volumes et l'impact sur le schéma.
- Un brouillon de `docs/prompts/phase-1.md`.

**Résultats :**
- 20 conflits relevés entre les anciens prompts et les règles actuelles.
- **vie-publique :**
  - `vp_discours.json` (231 Mo) ne contient **que des métadonnées**, sans le texte des discours.
  - Le texte n'existe que sur vie-publique.fr, qui bloque les robots. On ne contourne pas cette protection.
  - Depuis 2017, seules 11 des 30 personnes y prennent la parole.
- **Assemblée nationale :**
  - Les archives Syceron sont complètes et propres.
  - L'orateur est identifié par `id_acteur` (« PA » + l'identifiant Wikidata P4123), et chaque paragraphe a un
    horodatage vidéo (`stime`).
  - Les vrais problèmes sont la présidence de séance (Chenu, Guetté) et les deux identifiants de Bayrou.
- **Téléchargements :** les archives des 16e et 17e législatures sont dans `data/raw/`. Celle de la 15e (149 Mo) n'a
  jamais pu être téléchargée en entier.

**Laissé ouvert, puis dépassé :**
- Le brouillon `phase-1.md` (14 sessions) n'a jamais été enregistré.
- La question du marquage des questions des journalistes dans les interviews (« risque n° 1 ») est restée sans réponse.

Les deux sont sans objet depuis ADR-0011, qui repousse vie-publique après le MVP.

### B. Questions d'alignement avant de continuer

**Demande :**
- Le code est-il développé en TDD ?
- Qu'en est-il de l'éthique (tout le spectre politique) ?
- Quels comptes, et que peut faire chaque utilisateur ?
- Quelles autres questions ont été tranchées avant de coder ?

**Réponses principales :**
- **Tests :** ils accompagnaient chaque changement, mais n'étaient pas écrits avant le code.
- **Éthique :** il y avait une grille d'équilibre de 5 familles × 6 personnes.
- **Comptes :**
  - MVP : visiteurs anonymes et un seul admin.
  - V2 (S19–S25) : contributeurs.
  - V3 (S26–S29) : relecteurs et droit de réponse.
  - La table `app_user` (human, bot, admin) est déjà prête.

**Décisions** (devenues ADR-0010) :
- TDD strict.
- Plus rien sur la neutralité pour l'instant : les familles gauche / droite sont retirées du registre.

**Commits :**
- `554a4fd` : les familles retirées.
- `4720144` : les tests ne lisent plus jamais le `.env` du développeur. Ce bug cassait 91 tests d'intégration.
- `57afb3a` : ADR-0010, CLAUDE.md et `/step`.

**Vérification :** `paroles registry sync --dry-run` ne donnait aucun changement. Cette commande se lance depuis
`backend/`.

### C. Rétro de la phase 0, puis S03 et S04 (la conversation de travail principale)

1. **La skill `/retro` est créée.** C'est une revue en lecture seule d'une branche ou d'une phase.
2. **`/retro phase0` a tourné deux fois.** La seconde fois, la phase 0 était close (`make test-int` : 510 passés).
   Le commit `dcdb984` corrige la doc périmée : `START-HERE.md` et `scripts/init-repo.sh` sont supprimés, et leurs
   astuces sont passées dans `docs/ops/windows.md`.
3. **Les points faibles sont corrigés, tests d'abord :** `c67d47e`, `ba27f4a`, `7f882db`, `533bbc1`, `81e2dae`.
   La revue du schéma a ajouté `bfa1f69`. Le tout est poussé.
4. **Sources et direction du produit.** La décision : le produit d'abord, un format d'entrée unique, peu de sources pour
   l'instant, mais un premier jeu réel. Elle est devenue ADR-0011, avec la spec du format et la feuille de route
   restructurée (`2f1ec7c`).
5. **S03, le format d'entrée et l'import / export** (`7a2226b` … `5434b40`) :
   - `paroles data schema`, `paroles import FILE --as bot:an [--dry-run]` et `paroles export --out FILE` ;
   - migrations 0008 (précision des dates) et 0009 (index) ;
   - l'aller-retour import → export redonne le même fichier.
6. **ADR-0011 est accepté** (`aa10fc6`) et poussé.
7. **S04, l'adaptateur Assemblée nationale** (`04245f0` … `c85bfc0`). Décisions validées :
   - une déclaration = les paragraphes `PAROLE_GENERIQUE` consécutifs d'un même orateur sur un même point de l'ordre du
     jour, sans interruptions, présidence ni procédure ;
   - des fixtures synthétiques avec des orateurs fictifs ;
   - pas de longueur minimale ;
   - pas de commande de téléchargement.

   Nouvelle dépendance : `defusedxml`. L'archive réelle a révélé deux bugs, corrigés tests d'abord : la présidence
   reconnue aussi par son titre, et « séance unique ». Résultat : 681 séances donnent 1 936 déclarations pour
   17 personnes.
8. **Le critère d'acceptation de S04 est vérifié.** Le premier import a créé 1 936 déclarations. Le second en a créé 0,
   avec 1 936 inchangées. S04 est coché (`da2c71b`), commit non poussé jusqu'à cette passation.
9. **Arrêt de la conversation :** en attente de `/step S06`, que seul l'utilisateur peut lancer.

## 4. Ce qui reste à faire ou à décider

**Prochaine étape : `/step S06`.** Elle découpe les déclarations en passages de 60 à 180 mots, avec leur contexte, et
ajoute `GET /v1/statements/{id}`. Deux points à préparer :
- **Le fichier de 50 phrases françaises piégeuses** (`tests/fixtures/sentences_fr.txt`) : « M. », « art. 49.3 »,
  guillemets, points de suspension. Il sert à comparer spaCy et pysbd. Soit tu le fournis, soit Claude l'écrit avec des
  phrases synthétiques.
- **Une nouvelle dépendance** (spaCy ou pysbd), avec sa justification et un ADR.

**Sur GitHub :** ouvrir la PR `phase1` → `main` (lien au §1) et vérifier la CI (backend, frontend, gitleaks).

**Suites non bloquantes, notées pendant S03 et S04 :**
- `paroles adapt` et `paroles import` affichent une trace brute quand la base est injoignable.
- Un téléchargement reprenable des archives, pour la 15e et les autres législatures.
- Bayrou a deux identifiants Assemblée dans Wikidata. Il n'en a donc aucun en base, ni aucune déclaration :
  choisir lequel garder.
- Deux écritures simultanées sur une attribution d'orateur : la dernière gagne (les deux révisions restent).
  Faut-il la même protection que pour les déclarations avant S05 ?
- En S13 : un `EXPLAIN ANALYZE` des lectures publiques filtrées par statut de la personne.
- vie-publique : écrire à la DILA pour obtenir un export du texte. Proposé, jamais fait.
- 13 des 30 personnes n'ont aucune déclaration dans le jeu de départ (Macron, Philippe, Mélenchon, Roussel, Bardella,
  Glucksmann, Maréchal, Lisnard, Tondelier, Pécresse, Bertrand, Zemmour, Bayrou). C'est accepté : le produit doit
  savoir afficher « pas assez de données ».

## 5. Reprendre sur le nouveau poste

1. **Outils.** Dans PowerShell : `powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1`. Installer
   Docker Desktop. Dans Git Bash : `bash scripts/check-env.sh`. Facultatif : installer la GitHub CLI (`gh`), pour que
   Claude puisse ouvrir les PR et lire la CI.
2. **Le dépôt.** Le remote est en SSH : ajouter une clé SSH du nouveau poste à GitHub, puis :
   ```bash
   git clone git@github.com:Geriogerg/kiadi.git D:/kiadi   # même chemin qu'avant, utile pour l'étape 8
   cd D:/kiadi && git switch phase1
   ```
3. **`.env`, qui n'est jamais dans git.** Deux possibilités :
   - le copier depuis l'ancien poste par un moyen privé (clé USB ; ni e-mail, ni cloud) ;
   - ou faire `cp .env.example .env` et choisir de nouveaux mots de passe.

   Il faut `PAROLES_DATABASE_URL` (le propriétaire), `PAROLES_APP_DATABASE_URL` (le rôle `paroles_app`) et
   `POSTGRES_APP_PASSWORD`, avec `127.0.0.1` et non `localhost`.
4. **Dépendances :**
   ```bash
   cd backend && uv sync --all-groups && uv run pre-commit install && cd ..
   cd frontend && pnpm install && cd ..
   ```
5. **Base de dev :** `make db`, `make migrate`, `make seed`, puis `cd backend && uv run paroles registry sync`.
6. **Les données hors git :** `data/raw/` (environ 350 Mo), `data/seed/` (environ 5,5 Mo) et `data/cache/`.
   Soit les copier depuis l'ancien poste, soit refaire le jeu de départ. L'adresse de l'archive a été relevée le
   2 décembre 2026 :
   ```bash
   mkdir -p data/raw/an/17 data/seed
   curl -fL -o data/raw/an/17/syseron.xml.zip \
     https://data.assemblee-nationale.fr/static/openData/repository/17/vp/syceronbrut/syseron.xml.zip
   cd backend
   uv run paroles adapt an --zip ../data/raw/an/17/syseron.xml.zip --out ../data/seed/an-17.jsonl
   uv run paroles import ../data/seed/an-17.jsonl --as bot:an --dry-run
   uv run paroles import ../data/seed/an-17.jsonl --as bot:an
   ```
   Le 3 décembre, cela donnait 681 séances et 1 936 déclarations. La législature continue : une archive plus récente
   en donnera un peu plus. Le test `slow` sur l'archive réelle est sauté tant que le fichier est absent.
7. **Vérifier :** `make lint`, `make test` et `make test-int`. Le dernier demande Docker et dure 15 à 20 minutes.
   Si le port 8000 est pris : `make api API_PORT=8001`.
8. **Claude Code.** L'historique des conversations et la mémoire de Claude sont restés sur l'ancien poste, dans
   `%USERPROFILE%\.claude\projects\d--kiadi\`, hors de git. Pour les retrouver avec `/resume`, copier ce dossier au même
   endroit sur le nouveau poste. Le nom du dossier vient du chemin `D:\kiadi` : garder ce chemin. Sinon, ouvrir une
   nouvelle session et lui faire lire cette note. Ce que disait l'unique note de mémoire est repris au §3 A et au §5,
   étape 6.
9. **Reprendre :** `/step S06`.
