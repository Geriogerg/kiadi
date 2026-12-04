# Développement sous Windows 11 (Git Bash, sans WSL)

Le démarrage, les deux rôles de base de données, les deux façons de lancer l'API et les pièges communs à tous les
systèmes sont dans [`dev.md`](dev.md). Ce document ne garde que ce qui est propre à Windows (le poste du mainteneur
jusqu'au 4 décembre 2026).

Toutes les commandes se lancent depuis **Git Bash**, à la racine du dépôt. Les outils s'installent dans PowerShell :

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
```

## Pièges propres à Windows

### `localhost` attend 5 secondes
Sous Windows, `localhost` est d'abord résolu en IPv6 (`::1`), où Docker n'écoute pas. Chaque nouvelle connexion attend
alors 5 secondes avant de basculer en IPv4, et `/healthz` (délai de 3 secondes) répond `503` alors que la base
fonctionne. D'où la règle du projet : `127.0.0.1` dans `PAROLES_DATABASE_URL`.

### Ports déjà pris (5432 ou 8000)
Un PostgreSQL installé sur Windows occupe le port 5432. Symptôme : `ports are not available` ou `WinError 10013`.
Pour voir qui écoute : `netstat -ano | grep -E ":(5432|8000) "`. Changer de port : voir [`dev.md`](dev.md).

### Boucle d'événements asyncio et psycopg
psycopg en mode asynchrone ne fonctionne pas avec la boucle par défaut de Windows (`ProactorEventLoop`).

- `make api` lance uvicorn avec `--reload`, qui utilise la bonne boucle (`SelectorEventLoop`). Sans `--reload`, uvicorn
  en natif sous Windows prend l'autre boucle et `/healthz` répond `503` : en natif, toujours passer par `make api`.
- Les tests imposent la bonne boucle dans `backend/tests/conftest.py`.
- Sous macOS, sous Linux, dans Docker et en CI, le problème n'existe pas.

### Accents dans la sortie des commandes
La commande `paroles` écrit toujours en UTF-8, y compris dans Git Bash ou vers un fichier. Sans cela, Python sous
Windows utiliserait l'ancienne page de code et les noms accentués s'afficheraient mal.

### Shell
Le projet est prévu pour **Git Bash**. Un autre shell MSYS2 (invite `UCRT64`, `MINGW64`) fonctionne en général, mais
ce n'est pas l'environnement de référence : en cas de comportement étrange, réessayer dans Git Bash. Ne pas utiliser
WSL : sous Windows, `bash` peut désigner le lanceur WSL plutôt que Git Bash (d'où les hooks pre-commit sans `bash -c`).

### Outils et Claude Code
- `make`, `uv` ou `pnpm` introuvables : redémarrer VS Code (le `PATH` est relu au démarrage). Toujours absents : relancer
  `scripts/setup-windows.ps1`. `bash scripts/check-env.sh` vérifie les outils.
- `jq` (hooks de Claude Code) : `winget install jqlang.jq`.
- `Cannot connect to the Docker daemon` : lancer Docker Desktop et attendre « Engine running ».
- Hook en erreur avec `$'\r': command not found` : les scripts ont des fins de ligne Windows ;
  `sed -i 's/\r$//' .claude/hooks/*.sh`.
- Claude Code ne trouve pas Git Bash : ajouter
  `"env": {"CLAUDE_CODE_GIT_BASH_PATH": "C:\\Program Files\\Git\\bin\\bash.exe"}` dans `%USERPROFILE%\.claude\settings.json`.
- `pnpm install` ou les tests très lents : exclure le dossier du dépôt de l'analyse de Microsoft Defender
  (Sécurité Windows → Protection contre les virus et menaces → Exclusions).
- Le Python de l'environnement virtuel est `backend/.venv/Scripts/python.exe` (au lieu de `backend/.venv/bin/python`).
