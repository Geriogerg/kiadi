# La démo locale (S17, ADR-0029)

`make demo` lance le site sur un poste, avec un jeu de données publié, sans clé ni appel payant, à côté de
l'environnement de développement sans jamais le toucher : projet compose `paroles-demo`
(`docker-compose.demo.yml`), base et volume à lui, ports ouverts sur `127.0.0.1` seulement.

## Lancer la démo

Il faut Docker et git. Depuis un clone, sur le tag de la release (le site est construit depuis le clone, l'API vient
de l'image de la release) :

```sh
git clone https://github.com/Geriogerg/kiadi.git && cd kiadi
git checkout vX.Y.Z
make demo DEMO_VERSION=vX.Y.Z \
  DEMO_DUMP=https://github.com/Geriogerg/kiadi/releases/download/vX.Y.Z/paroles-demo.dump \
  DEMO_SHA256=<somme publiée avec la release>
```

Puis ouvrir http://localhost:3100 (l'API répond sur http://localhost:8100). Ports pris : `DEMO_WEB_PORT=…` et
`DEMO_API_PORT=…`.

`scripts/demo.sh` :

1. démarre la base de la démo ;
2. si elle est vide : télécharge le dump dans `data/demo/` (ou lit un fichier local), **refuse** un dump dont la
   somme SHA-256 diffère de `DEMO_SHA256`, ou qui contient des lignes d'une table absente de
   `deploy/backup/demo-tables.txt` ; puis le restaure en une transaction ;
3. démarre le reste : `migrate` (migrations plus récentes que le dump, connexion de `paroles_app`, comptes robots),
   l'API, le site.

Les fois suivantes, `make demo DEMO_VERSION=vX.Y.Z` suffit : la base est déjà remplie, rien n'est restauré.
`make demo-down` arrête la démo et garde ses données ; `docker volume rm paroles-demo_pgdata` les efface.

**Ce que montre la démo** : les personnes du dump et la recherche par affirmation. Depuis S32 (ADR-0030), l'image
d'une version publiée embarque le modèle NLI local : les passages trouvés sont classés dans les colonnes « Pour » et
« Contre », avec la conclusion, sans synthèse, sans clé et sans appel réseau. L'image d'une version antérieure à S32
montre les passages non classés. Les pages légales affichent « [à compléter] ».

⚠️ Durée non mesurée : le critère de S17 (« une recherche en moins de 10 minutes sur une machine vierge ») attend
la première release et le premier dump publiés. L'essentiel du temps : télécharger l'image de l'API (torch et les
poids des modèles) et construire le site.

## Faire le dump de démo (mainteneur)

Le dump est publié : il ne contient que des propos publics et rien d'un lecteur. `backup.sh demo-dump` le fait sous
le rôle de l'application, avec les lignes des seules tables listées dans `deploy/backup/demo-tables.txt` (personnes,
prises de parole, passages et leurs vecteurs, sources, thèmes, historique, comptes robots ; jamais les recherches,
retours, signalements, décisions, demandes de réponse ni coûts). Il **refuse** une base qui contient une prise de
parole ou un passage non public, ou un compte qui n'est pas celui d'un robot (ou qui a une adresse). On le fait
donc depuis une base construite pour la démo, jamais depuis la préproduction ni depuis la base de développement.

1. Une base à part, dans un conteneur jetable :
   ```sh
   docker run --detach --name paroles-demo-build -p 127.0.0.1:55432:5432 \
     -e POSTGRES_USER=paroles -e POSTGRES_PASSWORD=<mdp> -e POSTGRES_DB=paroles \
     pgvector/pgvector:0.8.7-pg18-bookworm
   export PAROLES_DATABASE_URL=postgresql+psycopg://paroles:<mdp>@127.0.0.1:55432/paroles
   export PAROLES_APP_DATABASE_URL=postgresql+psycopg://paroles_app:<mdp-app>@127.0.0.1:55432/paroles
   ```
   (les variables d'environnement passent avant `.env`).
2. Le schéma, les comptes robots et les personnes :
   ```sh
   cd backend
   uv run alembic upgrade head && uv run paroles admin enable-app-role && uv run paroles admin seed
   uv run paroles registry sync
   ```
3. Trois personnes du jeu de départ, importées, découpées, indexées et classées par thème :
   ```sh
   jq -c 'select(.person.wikidata_qid == "Q…" or .person.wikidata_qid == "Q…" or .person.wikidata_qid == "Q…")' \
     ../data/seed/an-17.jsonl > ../data/demo/entrees.jsonl
   uv run paroles import ../data/demo/entrees.jsonl --as bot:an
   uv sync --all-groups --extra ml && uv run paroles index embed
   uv run paroles topics assign
   ```
4. Le dump, la somme, la publication avec la release :
   ```sh
   docker build --tag paroles-backup:demo ../deploy/backup
   docker run --rm --network container:paroles-demo-build \
     --env PAROLES_APP_DATABASE_URL=postgresql+psycopg://paroles_app:<mdp-app>@127.0.0.1:5432/paroles \
     paroles-backup:demo backup.sh demo-dump > ../data/demo/paroles-demo.dump
   shasum -a 256 ../data/demo/paroles-demo.dump
   gh release upload vX.Y.Z ../data/demo/paroles-demo.dump
   docker rm --force paroles-demo-build
   ```
   La somme va dans les notes de la release. `data/demo/` et `*.dump` sont ignorés par git.

## Ce qui est testé

- `backend/tests/unit/test_demo_script.py` : un dump dont la somme ou la liste des tables diffère est refusé, rien
  n'est restauré ; la restauration n'a lieu qu'une fois ; la démo a son projet, aucun port de base, des ports sur
  `127.0.0.1` seulement, aucune clé.
- `backend/tests/integration/test_backup_restore.py` : le dump de démo ne garde aucune ligne des lecteurs, des coûts
  ni de la modération, se restaure dans un serveur neuf avec les mêmes personnes, prises de parole, passages et
  versions ; il refuse une base avec des données non publiques ou le compte d'une personne.
- ⚠️ Pas encore de tâche de CI qui restaure le dump publié : il n'existe pas encore.
