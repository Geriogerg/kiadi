# 6. Fichier CLAUDE.md et configuration Claude Code

Le fichier **`CLAUDE.md`** est à la racine du dépôt. Il est rédigé **en anglais** (langue du code) et reprend les principes en tête : Claude le relit au début de chaque session, c'est la meilleure place pour des règles qui ne doivent jamais être oubliées. Il reste court (moins de 150 lignes) et renvoie vers `docs/` pour le détail.

## 6.1 Ce qui est livré dans `.claude/`

| Fichier | Type | Rôle |
|---|---|---|
| `.claude/settings.json` | Paramètres projet (versionnés) | Permissions (autorise `make`, `uv run`, `pnpm`, `docker compose` limité à `up`, `ps`, `logs`, `exec` et `config`, git en lecture et commit ; **interdit** de lire et de modifier les fichiers de secrets `.env*` (pas `.env.example`), `rm -rf`, `push --force`) et déclaration des hooks. Une règle `Edit(...)` couvre aussi l'outil `Write` (https://code.claude.com/docs/en/permissions) |
| `.claude/hooks/protect-files.sh` | Hook `PreToolUse` (Edit\|Write) | **Bloque** (code de sortie 2) l'écriture dans `.env*`, dans les splits de test verrouillés, dans le client API généré et dans les migrations déjà commitées. Le message d'erreur est renvoyé à Claude, qui s'ajuste |
| `.claude/hooks/format-and-lint.sh` | Hook `PostToolUse` (Edit\|Write) | Formate (ruff format / prettier) et corrige (ruff --fix / eslint --fix) le fichier modifié, puis renvoie les erreurs restantes à Claude |
| `.claude/hooks/stop-checks.sh` | Hook `Stop` | Avant que Claude ne déclare avoir fini : mypy, import-linter, tests rapides et tsc **si du code a changé**. En cas d'échec, Claude doit continuer. Protégé contre les boucles infinies par `stop_hook_active` |
| `.claude/agents/ml-evaluator.md` | Sous-agent | Lance les évals (dev ou cassettes uniquement), compare aux résultats précédents, analyse les erreurs |
| `.claude/agents/schema-reviewer.md` | Sous-agent | Vérifie les migrations : réversibilité, révisions, filtres de visibilité, index, données personnelles |
| `.claude/skills/step/SKILL.md` | Commande `/step S07` | Exécute une étape de la roadmap en TDD : plan avec la liste des tests à valider → pour chaque comportement, test en échec (rouge) → code minimal (vert) → refactorisation → commit vert → critères → docs |
| `.claude/skills/adr/SKILL.md` | Commande `/adr "titre"` | Crée un ADR à partir du gabarit et met à jour l'index |
| `.claude/skills/eval/SKILL.md` | Commande `/eval stance dev` | Lance une éval, refuse le split test sans « final test » explicite, délègue l'analyse au sous-agent |
| `.claude/skills/retro/SKILL.md` | Commande `/retro phase1` (branche ou phase) | Rétrospective **en lecture seule** : compare le travail à `docs/05-roadmap.md` et `docs/prompts/phase-N.md`, liste fait / pas fait avec preuves (tests, commandes lancées), points faibles par gravité, écarts à `CLAUDE.md`, dérive de la doc et décisions à prendre ; vérifie que les tests ont précédé le code ; appelle `schema-reviewer` si pertinent |

Formats conformes à la documentation actuelle de Claude Code : les sous-agents de projet sont des fichiers Markdown avec un en-tête YAML dans `.claude/agents/` ; les skills de projet vivent dans `.claude/skills/<nom>/SKILL.md` (l'ancien format `.claude/commands/<nom>.md` fonctionne toujours) ; les hooks sont déclarés dans `.claude/settings.json`, reçoivent le JSON de l'événement sur l'entrée standard, et un code de sortie 2 bloque l'action en renvoyant stderr à Claude. Sources : https://code.claude.com/docs/en/hooks-guide · https://code.claude.com/docs/en/sub-agents · https://code.claude.com/docs/en/skills · https://code.claude.com/docs/en/memory

## 6.2 Installation

Les trois scripts sont exécutables dans git (mode 100755) : un clone les reçoit prêts à tourner. Un script non exécutable fait échouer le hook (« permission denied ») sans rien bloquer : `test_every_claude_hook_is_executable` (`backend/tests/unit/test_tooling.py`) l'empêche, et `test_protect_hook_blocks_secrets_files` lance le hook comme Claude Code le fait. Pour ajouter un hook : `git add` puis `git update-index --chmod=+x .claude/hooks/<nom>.sh`.

```bash
# prérequis des hooks : jq, uv, pnpm
jq --version && uv --version && pnpm --version
```

Dans VS Code : ouvre le dépôt, lance Claude Code (extension ou terminal intégré), puis tape `/hooks` pour vérifier que les 3 hooks sont chargés et `/agents` pour les sous-agents.

## 6.3 Façon de travailler recommandée

1. **Une session par étape** : `/step S03`. En cas de dérive, `/clear` puis relance avec le prompt de l'étape.
2. **Mode plan** systématique pour les étapes ; tu valides le plan, c'est là que tu as le plus d'effet sur la qualité. Le plan contient la **liste des tests** (nom et comportement attendu) : c'est la spécification de l'étape, relis-la en priorité.
3. **TDD** : Claude écrit chaque test avant le code, le lance et montre qu'il échoue pour la bonne raison, puis écrit le code minimal qui le fait passer. Le rouge et le vert se font dans le même tour (le hook `Stop` refuse de finir un tour avec des tests en échec) ; chaque commit est vert et contient le test avec son code. Le résumé de fin d'étape liste chaque test avec sa preuve rouge → vert.
4. Les étapes qui ont une étape « STOP » (S04, puis S31 quand vie-publique reviendra) : tu fournis les fixtures ou validations demandées. C'est voulu : ce sont les points où une erreur d'interprétation des données coûte le plus cher.
5. Fin d'étape : `git push` sur `main` (pas de branche ni de PR), puis CI verte (`gh run list --branch main --limit 1`). Ne commence pas l'étape suivante sur une CI rouge.
6. Mémoire : si tu corriges Claude sur une convention récurrente, ajoute une ligne dans `CLAUDE.md`, section *Working rules* ou *Do NOT* (garde-le court : moins de 150 lignes).

## 6.4 Points d'attention

- Le hook `Stop` lance des tests : garde le marqueur `slow` pour tout test de plus de 2 s, sinon chaque fin de tour devient lente.
- Les hooks utilisent `jq` : installe-le (`brew install jq` sous macOS, `apt install jq` sous Linux). Sans `jq`, `protect-files.sh` échoue sans bloquer (seul le code de sortie 2 bloque).
- Claude Code recharge `.claude/settings.json` pendant la session : une modification des permissions ou des hooks vaut tout de suite.
- `allowed-tools` d'une skill ne vaut que pour le tour où elle est invoquée.
- Avant de lancer une éval « live », le sous-agent `ml-evaluator` demande une confirmation, parce que ça coûte de l'argent.
