# Environnement de développement

Poste de développement : **macOS** (depuis le 4 décembre 2026). Les mêmes commandes `make` fonctionnent sous Linux,
en CI. Windows n'est plus pris en charge (décision du 4 décembre 2026).

Postgres tourne dans Docker ; l'API et le site tournent en natif pour un rechargement rapide.

## Outils

- Docker (Docker Desktop ou un moteur équivalent), uv, Node 24 et pnpm, make, git, jq (utilisé par les hooks de
  Claude Code). Facultatif : la GitHub CLI (`gh`), pour que Claude puisse lire la CI.
- macOS : `brew install uv jq gh` avec Homebrew ; Node 24 par un gestionnaire de versions (par exemple fnm), puis pnpm.
- `bash scripts/check-env.sh` vérifie les outils.

## Démarrage

1. Docker doit être lancé.
2. Copier `.env.example` vers `.env` et choisir **deux** mots de passe (voir « Deux rôles de base de données ») :
   celui du propriétaire (`POSTGRES_PASSWORD`, repris dans `PAROLES_DATABASE_URL`) et celui de l'application
   (`POSTGRES_APP_PASSWORD`, repris dans `PAROLES_APP_DATABASE_URL`).
3. Installer les dépendances :
   ```bash
   cd backend && uv sync --all-groups && uv run pre-commit install && cd ..
   cd frontend && pnpm install && cd ..
   ```
4. `make db`, puis `make migrate` (crée ou met à jour les tables, puis autorise le rôle de l'application à se
   connecter), puis `make seed` (crée les comptes robots, une fois), puis `make api` dans un autre terminal, puis
   `curl -s 127.0.0.1:8000/healthz`.
5. Charger les personnes : `cd backend && uv run paroles registry sync`.

## Jeu de départ : Assemblée nationale, 17ᵉ législature (ADR-0011)

Les données réelles restent hors du dépôt (`data/raw/`, `data/seed/` et `data/cache/` sont ignorés par git). Pour
reconstruire le jeu de départ (adresse de l'archive relevée le 2 décembre 2026) :

```bash
mkdir -p data/raw/an/17 data/seed
curl -fL -o data/raw/an/17/syseron.xml.zip \
  https://data.assemblee-nationale.fr/static/openData/repository/17/vp/syceronbrut/syseron.xml.zip
cd backend
uv run paroles adapt an --zip ../data/raw/an/17/syseron.xml.zip --out ../data/seed/an-17.jsonl
uv run paroles import ../data/seed/an-17.jsonl --as bot:an --dry-run
uv run paroles import ../data/seed/an-17.jsonl --as bot:an
uv run paroles segment
```

Le 3 décembre 2026, cela donnait 681 séances et 1 936 prises de parole pour 17 personnes. La législature continue :
une archive plus récente en donne un peu plus. Les tests `slow` sur l'archive réelle et sur le jeu de départ sont
sautés tant que les fichiers sont absents. Détails de l'adaptateur : `docs/11-format-entree.md` §11.10.

L'import découpe en passages les prises de parole qu'il crée ou révise (S06, §3.3.3 de `docs/03-architecture.md`).
`paroles segment` découpe les autres : celles importées avant S06, ou celles dont les passages ont été coupés par des
règles plus anciennes (`SEGMENTER_VERSION`, ADR-0012). Relancé, il ne fait rien.

**Mise à jour d'une base antérieure à S06** : `make migrate` (migrations 0010 et 0011). Relancer ensuite les commandes
`paroles adapt an`, `paroles import` et `paroles segment` ci-dessus : les versions 2 à 5 de l'adaptateur retirent
des didascalies que la v1 laissait. Le 5 décembre 2026, sur la base de développement :
- l'import d'un jeu v2 sur une base v1 a révisé 546 prises de parole (537 pour leur texte, 9 pour leur horodatage) et
  en a laissé 1 402 inchangées ;
- `paroles segment` a découpé ces 1 402 prises de parole en 2 570 passages ;
- l'import du jeu v3 a ensuite révisé 38 prises de parole (espaces seulement), celui du jeu v4 une seule (son
  horodatage), et celui du jeu v5 aucune (même texte que la v4) ;
- au total : 4 479 passages, 236 mots au plus.

Depuis un jeu v1, l'écart avec la v5 (comme avec la v4) porte sur 539 prises de parole.

**Reconstruction après la version 6 de l'adaptateur (R09)** : la v6 garde toute la parole des députés (défenses
d'amendement, questions, rappels au règlement) et regroupe donc autrement les paragraphes. Un réimport sur la base
actuelle laisserait en ligne des prises de parole v5 que la v6 n'émet plus (constat M-06 ; R10 n'est pas fait) : on
reconstruit la base de développement depuis zéro. Rien n'en dépend encore : le jeu d'évaluation v1 ne contient que
des hypothèses, aucun jugement sur un passage. **Avec l'accord du mainteneur seulement** :

```bash
make down
docker volume rm paroles_pgdata        # efface la base de développement (et seulement elle)
make db && make migrate && make seed
cd backend
uv run paroles registry sync
uv run paroles adapt an --zip ../data/raw/an/17/syseron.xml.zip --out ../data/seed/an-17.jsonl
#   lire le rapport : « Speaker names not those of the registry » doit être 0, sinon corriger persons.yaml
uv run paroles import ../data/seed/an-17.jsonl --as bot:an --dry-run
uv run paroles import ../data/seed/an-17.jsonl --as bot:an
uv run paroles segment
uv run paroles index embed --device auto   # ou le lot GPU (docs/ops/gpu-batch.md)
```

Le 9 décembre 2026 (archive du 4 décembre, adaptateur v6), cela a donné :
- 688 séances lues et 2 436 prises de parole pour 17 personnes, dans 430 séances (v5 : 1 948 dans 420) ;
- 727 443 mots gardés, au lieu de 655 785 en v5 (+11 %) ;
- 0 nom d'orateur différent de ceux du registre, et 113 prises de parole de moins de 10 mots ;
- 5 083 passages (v5 : 4 479), de 234 mots au plus, tous recherchables ;
- `index embed --model qwen3-embedding-0.6b --device auto` (MPS) : 5 083 vecteurs.

Les quatre tests `slow` passent sur l'archive et le nouveau jeu.

## Deux rôles de base de données

Le développement utilise les mêmes droits que la production : l'application ne se connecte jamais avec le propriétaire.

| Rôle | Variable | Utilisé par | Peut |
|---|---|---|---|
| Propriétaire (`POSTGRES_USER`) | `PAROLES_DATABASE_URL` | `make migrate`, `make seed` | tout |
| `paroles_app` | `PAROLES_APP_DATABASE_URL` | `make api`, `paroles registry sync`, `paroles import`, `paroles ops purge`, le worker, les tests | lire et écrire ; jamais modifier `revision` ni `audit_event`, ni le texte d'un passage, ni modifier ou supprimer une recherche (`claim_query`), ni créer de table |

Dans `.env` :

```
PAROLES_APP_DATABASE_URL=postgresql+psycopg://paroles_app:<mot de passe de l'application>@127.0.0.1:5432/paroles
POSTGRES_APP_PASSWORD=<le même mot de passe>
```

- Le port et le nom de la base sont ceux de `PAROLES_DATABASE_URL` ; seuls l'utilisateur (`paroles_app`) et le mot de passe changent.
- `POSTGRES_APP_PASSWORD` ne sert qu'à `make up-full` (l'API dans Docker joint la base par un autre nom d'hôte).
- `make migrate` applique les migrations puis lance `paroles admin enable-app-role`, qui donne ce mot de passe au rôle.
  Pour le changer : le modifier dans `.env`, puis relancer `make migrate`.
- Sans `PAROLES_APP_DATABASE_URL`, `make api` et `paroles registry sync` s'arrêtent avec le message
  `PAROLES_APP_DATABASE_URL is not set` : c'est voulu, il n'y a pas de repli sur le propriétaire.
- `password authentication failed for user "paroles_app"` : le mot de passe de `.env` n'est pas celui du rôle, relancer `make migrate`.
- Une `PAROLES_APP_DATABASE_URL` qui nomme un autre utilisateur que `paroles_app` (le propriétaire, par exemple) est
  refusée au démarrage (R15).

### Purge de rétention (R15)

```bash
cd backend && uv run paroles ops purge --dry-run   # compte ce qui partirait, ne change rien
cd backend && uv run paroles ops purge             # empreintes > 30 jours effacées, recherches et retours > 12 mois supprimés
```

La commande tourne avec `paroles_app` et appelle la fonction `purge_expired_client_data()` du propriétaire
(migrations 0018 et 0020) : les durées de `docs/legal/retention.md` et l'horloge sont celles de la base, la commande ne choisit
rien. En production, la lancer chaque jour (S17). Tout se fait dans une transaction : une première purge sur une base
qui a déjà des mois de recherches en supprime beaucoup d'un coup et verrouille ces lignes jusqu'à la fin ; la lancer
en heure creuse, puis `VACUUM ANALYZE claim_query`.

`make help` liste toutes les cibles.

## Deux façons de lancer l'API : l'une **ou** l'autre

| Mode | Commandes | L'API tourne | Usage |
|---|---|---|---|
| Développement | `make db`, puis `make api` | en natif, rechargée à chaque modification du code | presque toujours |
| Tout dans Docker | `make up-full`, puis `make down` | dans un conteneur, comme en production | de temps en temps, pour vérifier les images |

Les deux utilisent le même port : arrêter `make api` (Ctrl+C) avant `make up-full`, sinon `ports are not available`.
Pour faire tourner les deux en même temps, mettre un autre `API_PORT` dans `.env` (utilisé seulement par `make up-full`).
Le conteneur Postgres est commun aux deux modes. En natif, toujours lancer l'API par `make api`.

## Recherche et vecteurs (S07, ADR-0013)

Les modèles d'embedding tournent en local avec torch et transformers, dans l'extra optionnel `ml` (la CI ne
l'installe pas) :

```bash
cd backend
uv sync --all-groups --extra ml
uv run paroles index embed --device auto   # vectorise les passages publics sans vecteur (GPU du Mac si dispo)
uv run paroles search Q… "Il faut repousser l'âge de départ à la retraite" --limit 5
```

- Le premier usage télécharge le modèle dans `~/.cache/huggingface` (environ 1,2 Go pour Qwen3-Embedding-0.6B,
  2,3 Go pour BGE-M3). Ensuite, `HF_HUB_OFFLINE=1` évite tout appel au Hub.
- `paroles index embed` reprend où il s'était arrêté. Sur le jeu de départ (4 479 passages), il a pris 13 min 43 s
  sur le GPU du Mac (`--device auto`). Pour un gros volume ou une machine louée :
  `docs/ops/gpu-batch.md`.
- L'index ne contient les vecteurs que d'un seul modèle. Pour changer de modèle : régler `PAROLES_EMBEDDER`, puis
  `paroles index embed --replace`, qui efface d'abord tous les vecteurs. Sans `--replace`, la commande refuse.
  L'effacement réécrit toutes les lignes de `passage` en une transaction : ne pas lancer d'import ni de
  `paroles segment` en même temps, puis passer `VACUUM ANALYZE passage`.
- La recherche (et `paroles search`) refuse de tourner tant que l'index est vide ou d'un autre modèle que
  `PAROLES_EMBEDDER`.
- Tests avec les vrais modèles : `uv run pytest -m ml` (scores des fiches de modèle, latence d'une requête sur CPU,
  qualité de la recherche sur le corpus synthétique de `backend/tests/fixtures/search/`).
- Temps des requêtes dans la base (EXPLAIN ANALYZE) et d'une recherche complète :
  `uv run python ../scripts/explain_search.py [--persons 3] [--plans]`.
- Les mêmes requêtes sur 300 000 passages synthétiques, dans un conteneur jetable (Docker, environ 6 Go de mémoire,
  3 minutes environ) : `uv run python ../scripts/search_scale_check.py [NOMBRE]`.

## Recherche par affirmation dans l'API (S11, ADR-0018)

`make api` sert `paroles.asgi:create_app`, qui charge les modèles de la configuration et les passe à l'API :

- **sans l'extra `ml`** : `POST /v1/claims/search` répond 503 (le reste de l'API fonctionne), avec l'événement de
  journal `claim_search_unavailable` au démarrage. Installer l'extra (`uv sync --all-groups --extra ml`) et remplir
  l'index (`paroles index embed`) d'abord ;
- **sans `PAROLES_MISTRAL_API_KEY`** : la recherche marche, mais les passages sortent « non classés » (raison
  `unavailable`), sans conclusion ni synthèse (événement `claim_search_without_llm`) ;
- **avec la clé** : chaque recherche classe ses passages et écrit sa synthèse, dans le budget mensuel
  (`PAROLES_LLM_MONTHLY_BUDGET_EUR`) ;
- **avec la clé, sans dépense** : `PAROLES_LLM_MONTHLY_BUDGET_EUR=0 make api` (la variable passe avant `.env`) ; les
  passages sortent « non classés » (raison `budget`), sans synthèse. Ne pas faire d'appel avant l'étape 1 de R06
  (`docs/ops/eval-stance.md` §5 : pas d'usage des données pour l'entraînement dans la console Mistral).

Essai à la main (identifiant d'une personne active dans `person`) :

```bash
curl -s -X POST 127.0.0.1:8000/v1/claims/search -H 'content-type: application/json' \
  -d '{"person_id": "<uuid>", "hypothesis": "Il faut repousser l'"'"'âge de départ à la retraite"}'
curl -sN 127.0.0.1:8000/v1/claims/<query_id>/stream      # le flux SSE
curl -s 127.0.0.1:8000/v1/claims/<query_id>              # le résultat stocké (lien de partage)
```

- 30 recherches par heure et par client (`PAROLES_CLAIM_RATE_LIMIT`) : en local, toutes les requêtes viennent de
  `127.0.0.1`. Un client IPv4 est compté par son adresse, un client IPv6 par son préfixe /64 (il en tire des
  adresses à volonté, R14). Le compteur se remet à zéro au redémarrage tant que `PAROLES_FINGERPRINT_SALT` n'est
  pas réglé ; en production (`PAROLES_ENV=prod`), l'application refuse de démarrer sans cette clé, sans
  `PAROLES_API_CORS_ORIGINS` et sans `PAROLES_APP_DATABASE_URL`.
- Derrière un proxy (Caddy, S17), l'adresse du client vient de `X-Forwarded-For`. uvicorn ne lit cet en-tête que
  s'il vient d'une adresse de confiance : `--forwarded-allow-ips` (127.0.0.1 par défaut). Dans Compose, le proxy
  n'est pas en 127.0.0.1 : ajouter `--forwarded-allow-ips <adresse du proxy sur le réseau Compose>` à la commande
  de l'API, sinon tous les clients partagent la limite du proxy. Jamais `*` : n'importe qui pourrait alors
  choisir son adresse, et donc son compteur.
- Journaux (R14) : le journal d'accès d'uvicorn est coupé (`--no-access-log` dans `make api`, l'image et Compose ;
  il écrit l'adresse et la chaîne de requête de chaque client). Les erreurs d'uvicorn passent par structlog. Une
  erreur de la base n'écrit ni ses paramètres (`hide_parameters`) ni le `DETAIL` de PostgreSQL, qui cite la ligne
  refusée : ni hypothèse ni empreinte dans les journaux.
- Le journal `claim_streamed` donne, pour chaque flux, `first_result_ms` et `total_ms` (la latence à mesurer à S17).

## Site web (S12, ADR-0023)

`make web` lance le site en natif sur http://localhost:3000. Les pages appellent l'API **depuis le navigateur**, à
l'adresse `NEXT_PUBLIC_API_URL` : `make web` la fixe à `http://localhost:$(API_PORT)` (8000 par défaut ;
`make web API_PORT=8001` si l'API tourne ailleurs). Deux conséquences :

- ouvrir le site à **http://localhost:3000**, pas à `http://127.0.0.1:3000` : l'API n'accepte que les origines de
  `PAROLES_API_CORS_ORIGINS` (`["http://localhost:3000"]` dans `.env.example`). Avec une autre origine, la liste des
  personnes reste vide et la console du navigateur affiche une erreur CORS ;
- dans une image (`make up-full`), l'adresse est fixée **à la construction** (argument `NEXT_PUBLIC_API_URL` de
  `frontend/Dockerfile`) : changer `API_PORT` demande de reconstruire l'image `web`. Vide, elle désigne la même
  origine que les pages (production, derrière le proxy).

Pages : `/recherche` (formulaire), `/recherche/<id>` (résultat ; l'adresse se partage, la page n'est pas indexable
et son titre ne contient jamais l'hypothèse), `/parole/<id>` (une prise de parole : texte, contexte, source, copies
archivées, vérification, historique ; S13), `/personne/<id>` (profil : identité, thèmes, chronologie ; S14), `/methodologie`, `/signaler` et `/droit-de-reponse` (pages d'attente
jusqu'à S15). Tous les
textes sont dans `frontend/src/i18n/fr.ts` : eslint refuse un texte écrit dans un composant.

`/personne/<id>` est rendue **par le serveur** du site, qui appelle lui-même l'API : à l'adresse `API_INTERNAL_URL`
si elle est définie (lue à l'exécution : `http://api:8000` dans `docker-compose.yml`), sinon à l'adresse publique
(`make web` n'a rien à régler). Les thèmes n'apparaissent qu'après `cd backend && uv run paroles topics assign`, à
relancer après chaque import (`docs/ops/eval-topics.md`).

`/methodologie` affiche `docs/methodology.md` : le fichier est lu et rendu **à la construction** du site
(`frontend/src/lib/methodology.ts`), pas à chaque requête. Avec `make web`, une modification du fichier se voit au
rechargement de la page. Dans l'image `web`, il arrive par un contexte de construction nommé (`docs`, déclaré dans
`docker-compose.yml`) : une modification demande de reconstruire l'image. Le document s'écrit avec des espaces
ordinaires ; le rendu pose les espaces insécables de la ponctuation française. Un titre prend une ancre par
`## Titre {#ancre}` ; l'ancre `conclusion` est celle du lien « Voir la formule » d'un résultat : un test la garde.
L'encadré « Méthode en service » vient de `GET /v1/methodology` : il dit « non disponible » si l'API tourne sans les
modèles de recherche.

Tests :

```bash
cd frontend && pnpm test                             # composants et bibliothèques (Vitest, jsdom)
cd frontend && pnpm exec playwright install chromium # une fois : le navigateur des tests de bout en bout
make e2e                                             # Docker lancé ; construit le site, démarre tout, lance les tests
```

`make e2e` n'utilise ni la base de développement ni `.env` : Playwright démarre `backend/tests/e2e_server.py`
(PostgreSQL en conteneur, migrations, séance fictive, modèles factices, port 8010) et le site construit (port 3010),
puis les arrête. Le rapport d'un échec est dans `frontend/test-results/`. Pour regarder ce site de test à la main,
lancer les deux commandes `webServer` de `frontend/playwright.config.ts`.

Lighthouse (critère de S12 : accessibilité ≥ 95) se lance à la main, sur le site de test, avec le Chromium de
Playwright ; il n'est pas une dépendance du projet :

```bash
cd frontend
CHROME_PATH="$(node -e "console.log(require('@playwright/test').chromium.executablePath())")" \
  pnpm dlx lighthouse http://127.0.0.1:3010/recherche --only-categories=accessibility --chrome-flags="--headless=new"
```

Mesure du 9 décembre 2026 (Lighthouse 13.7.0) : 100 sur le formulaire et sur une page de résultat, mobile et bureau.

## Pièges connus

### `127.0.0.1`, pas `localhost`, dans `PAROLES_DATABASE_URL`
Règle du projet : l'adresse IPv4 évite qu'une connexion essaie d'abord `localhost` en IPv6 (`::1`), où le Postgres
de Docker peut ne pas écouter ; `/healthz` (délai de 3 secondes) répondrait alors `503` alors que la base fonctionne.

### Ports déjà pris (5432 ou 8000)
Un autre PostgreSQL occupe parfois le port 5432 ; d'autres logiciels occupent parfois le port 8000. Pour voir qui
écoute sous macOS : `lsof -nP -iTCP:5432 -sTCP:LISTEN`.

- Base : mettre `POSTGRES_PORT=55432` dans `.env` et le même port dans `PAROLES_DATABASE_URL`.
- API en natif : `make api API_PORT=8001`.
- API dans Docker (`make up-full`) : mettre `API_PORT=8001` dans `.env`.
- Site web : `make web WEB_PORT=3001` en natif ; `WEB_PORT=3001` dans `.env` pour `make up-full`. Ajouter alors
  `http://localhost:3001` à `PAROLES_API_CORS_ORIGINS`.

### Tests d'intégration (testcontainers)
`make test-int` démarre un vrai Postgres (`pgvector/pgvector:pg18`) via Docker. Aucune variable d'environnement
n'est nécessaire avec la configuration par défaut de Docker Desktop : les tests créent leur propre rôle `paroles_app`
dans ce conteneur et s'y connectent avec lui, sans lire `.env`. Le premier lancement télécharge l'image.
Si le conteneur auxiliaire de nettoyage (« Ryuk ») ne démarre pas, `TESTCONTAINERS_RYUK_DISABLED=true` le désactive
(les conteneurs de test sont alors arrêtés par les tests eux-mêmes).

### Mot de passe de la base
- Le mot de passe de `POSTGRES_PASSWORD` et celui de `PAROLES_DATABASE_URL` doivent être identiques. Sinon `/healthz`
  répond `503` et `docker compose logs db` affiche `password authentication failed for user "paroles"`.
- L'API lit `.env` au démarrage seulement (`--reload` ne surveille que le code) : après une modification de `.env`,
  arrêter puis relancer `make api`.
- Le volume Docker garde le mot de passe choisi au premier `make db`. Le changer ensuite dans `.env` ne suffit pas :
  `docker compose down -v` supprime le volume (et les données locales) pour repartir de zéro.
- Éviter les caractères `@ : / # ? %` dans les deux mots de passe (propriétaire et application) : ils sont insérés tels quels dans les URL de connexion.

### Outils
- `make`, `uv` ou `pnpm` introuvables après une installation : ouvrir un nouveau terminal (ou redémarrer VS Code, qui
  relit le `PATH` au démarrage).
- `Cannot connect to the Docker daemon` : lancer Docker et attendre que le moteur soit prêt.
