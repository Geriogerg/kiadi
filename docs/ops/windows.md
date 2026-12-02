# Développement sous Windows 11 (Git Bash, sans WSL)

Postgres tourne dans Docker ; l'API (et bientôt le frontend) tournent en natif pour un rechargement rapide.
Toutes les commandes se lancent depuis **Git Bash**, à la racine du dépôt.

## Démarrage

1. Docker Desktop doit être lancé.
2. Copier `.env.example` vers `.env` et choisir **deux** mots de passe (voir « Deux rôles de base de données ») :
   celui du propriétaire (`POSTGRES_PASSWORD`, repris dans `PAROLES_DATABASE_URL`) et celui de l'application
   (`POSTGRES_APP_PASSWORD`, repris dans `PAROLES_APP_DATABASE_URL`).
3. `make db`, puis `make migrate` (crée ou met à jour les tables, puis autorise le rôle de l'application à se connecter), puis `make seed` (crée les comptes robots, une fois), puis `make api` dans un autre terminal, puis `curl -s localhost:8000/healthz`.

## Deux rôles de base de données

Le développement utilise les mêmes droits que la production : l'application ne se connecte jamais avec le propriétaire.

| Rôle | Variable | Utilisé par | Peut |
|---|---|---|---|
| Propriétaire (`POSTGRES_USER`) | `PAROLES_DATABASE_URL` | `make migrate`, `make seed` | tout |
| `paroles_app` | `PAROLES_APP_DATABASE_URL` | `make api`, `paroles registry sync`, le worker, les tests | lire et écrire ; jamais modifier `revision` ni `audit_event`, ni créer de table |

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

### Accents dans la sortie des commandes

La commande `paroles` écrit toujours en UTF-8, y compris dans Git Bash ou vers un fichier. Sans cela, Python sous Windows utiliserait l'ancienne page de code et les noms accentués s'afficheraient mal.

### Shell
Le projet est prévu pour **Git Bash**. Un autre shell MSYS2 (invite `UCRT64`, `MINGW64`) fonctionne en général, mais
ce n'est pas l'environnement de référence : en cas de comportement étrange, réessayer dans Git Bash.

### Outils et Claude Code
- `make`, `uv` ou `pnpm` introuvables : redémarrer VS Code (le `PATH` est relu au démarrage). Toujours absents : relancer
  `scripts/setup-windows.ps1`. `bash scripts/check-env.sh` vérifie les outils.
- `Cannot connect to the Docker daemon` : lancer Docker Desktop et attendre « Engine running ».
- Hook en erreur avec `$'\r': command not found` : les scripts ont des fins de ligne Windows ;
  `sed -i 's/\r$//' .claude/hooks/*.sh`.
- Claude Code ne trouve pas Git Bash : ajouter
  `"env": {"CLAUDE_CODE_GIT_BASH_PATH": "C:\\Program Files\\Git\\bin\\bash.exe"}` dans `%USERPROFILE%\.claude\settings.json`.
- `pnpm install` ou les tests très lents : exclure le dossier du dépôt de l'analyse de Microsoft Defender
  (Sécurité Windows → Protection contre les virus et menaces → Exclusions).
