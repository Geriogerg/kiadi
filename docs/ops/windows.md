# Développement sous Windows 11 (Git Bash, sans WSL)

Postgres tourne dans Docker ; l'API (et bientôt le frontend) tournent en natif pour un rechargement rapide.
Toutes les commandes se lancent depuis **Git Bash**, à la racine du dépôt.

## Démarrage

1. Docker Desktop doit être lancé.
2. Copier `.env.example` vers `.env` et choisir un mot de passe (`POSTGRES_PASSWORD`, repris dans `PAROLES_DATABASE_URL`).
3. `make db`, puis `make migrate` (crée ou met à jour les tables), puis `make seed` (crée les comptes robots, une fois), puis `make api` dans un autre terminal, puis `curl -s localhost:8000/healthz`.

`make help` liste toutes les cibles.

## Deux façons de lancer l'API : l'une **ou** l'autre

| Mode | Commandes | L'API tourne | Usage |
|---|---|---|---|
| Développement | `make db`, puis `make api` | en natif, rechargée à chaque modification du code | presque toujours |
| Tout dans Docker | `make up-full`, puis `make down` | dans un conteneur, comme en production | de temps en temps, pour vérifier les images |

Les deux utilisent le même port : arrêter `make api` (Ctrl+C) avant `make up-full`, sinon `ports are not available`.
Pour faire tourner les deux en même temps, mettre un autre `API_PORT` dans `.env` (utilisé seulement par `make up-full`).
Le conteneur Postgres est commun aux deux modes.

## Pièges connus

### Utiliser `127.0.0.1`, pas `localhost`, dans `PAROLES_DATABASE_URL`
Sous Windows, `localhost` est d'abord résolu en IPv6 (`::1`), où Docker n'écoute pas. Chaque nouvelle connexion attend
alors 5 secondes avant de basculer en IPv4, et `/healthz` (délai de 3 secondes) répond `503` alors que la base fonctionne.

### Ports déjà pris (5432 ou 8000)
Un PostgreSQL installé sur Windows occupe le port 5432 ; d'autres logiciels occupent parfois le port 8000.
Symptôme : `ports are not available` ou `WinError 10013`. Pour voir qui écoute : `netstat -ano | grep -E ":(5432|8000) "`.

- Base : mettre `POSTGRES_PORT=55432` dans `.env` et le même port dans `PAROLES_DATABASE_URL`.
- API en natif : `make api API_PORT=8001`.
- API dans Docker (`make up-full`) : mettre `API_PORT=8001` dans `.env`.
- Site web : `make web WEB_PORT=3001` en natif ; `WEB_PORT=3001` dans `.env` pour `make up-full`.

### Boucle d'événements asyncio et psycopg
psycopg en mode asynchrone ne fonctionne pas avec la boucle par défaut de Windows (`ProactorEventLoop`).

- `make api` lance uvicorn avec `--reload`, qui utilise la bonne boucle (`SelectorEventLoop`). Sans `--reload`, uvicorn
  en natif sous Windows prend l'autre boucle et `/healthz` répond `503` : en natif, toujours passer par `make api`.
- Les tests imposent la bonne boucle dans `backend/tests/conftest.py`.
- Dans Docker et en CI (Linux), le problème n'existe pas.

### Tests d'intégration (testcontainers)
`make test-int` démarre un vrai Postgres (`pgvector/pgvector:pg18`) via Docker Desktop. Aucune variable d'environnement
n'est nécessaire avec la configuration par défaut de Docker Desktop. Le premier lancement télécharge l'image.
Si le conteneur auxiliaire de nettoyage (« Ryuk ») ne démarre pas, `TESTCONTAINERS_RYUK_DISABLED=true` le désactive
(les conteneurs de test sont alors arrêtés par les tests eux-mêmes).

### Mot de passe de la base
- Le mot de passe de `POSTGRES_PASSWORD` et celui de `PAROLES_DATABASE_URL` doivent être identiques. Sinon `/healthz`
  répond `503` et `docker compose logs db` affiche `password authentication failed for user "paroles"`.
- L'API lit `.env` au démarrage seulement (`--reload` ne surveille que le code) : après une modification de `.env`,
  arrêter puis relancer `make api`.
- Le volume Docker garde le mot de passe choisi au premier `make db`. Le changer ensuite dans `.env` ne suffit pas :
  `docker compose down -v` supprime le volume (et les données locales) pour repartir de zéro.
- Éviter les caractères `@ : / # ? %` dans le mot de passe : il est inséré tel quel dans l'URL de connexion.

### Accents dans la sortie des commandes

La commande `paroles` écrit toujours en UTF-8, y compris dans Git Bash ou vers un fichier. Sans cela, Python sous Windows utiliserait l'ancienne page de code et les noms accentués s'afficheraient mal.

### Shell
Le projet est prévu pour **Git Bash**. Un autre shell MSYS2 (invite `UCRT64`, `MINGW64`) fonctionne en général, mais
ce n'est pas l'environnement de référence : en cas de comportement étrange, réessayer dans Git Bash.
