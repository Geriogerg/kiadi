# START HERE: launch the project on Windows tonight

This folder is the project's starting repository. There is no code yet: Claude Code writes it, session after session,
by following `docs/prompts/phase-0.md`.

## 1. Put the folder in the right place (2 min)

Unzip so that you get **`C:\code\paroles\`**, with `CLAUDE.md` directly inside it.
Avoid OneDrive, Desktop and Documents if they are synced by OneDrive, which locks files.

## 2. Install the tools (15–20 min, once)

In **PowerShell** (normal user, not admin):

```powershell
cd C:\code\paroles
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
```

This installs Git (with Git Bash), Docker Desktop, VS Code, uv, Node LTS, jq, make, Claude Code, pnpm and Python 3.13.
Then:
1. **Reboot** (or at least close every terminal and VS Code).
2. Start **Docker Desktop** once (accept the defaults; it uses WSL 2 in the background, and you never need to touch it).
3. Set your Git identity: `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"`.

## 3. Open in VS Code and check (3 min)

- VS Code → *File → Open Folder* → `C:\code\paroles`. Accept the recommended extensions (bottom-right popup).
- Open a terminal (*Terminal → New Terminal*). It should be **Git Bash**. If it isn't, use the `+ ▾` menu → Git Bash.

```bash
bash scripts/check-env.sh
bash scripts/init-repo.sh            # git init + first commit + branch phase0/bootstrap
```

Optional, to push to GitHub: create an empty **private** repository, add your SSH key
(`ssh-keygen -t ed25519`, then paste `~/.ssh/id_ed25519.pub` into GitHub → Settings → SSH keys), then:
`bash scripts/init-repo.sh git@github.com:<you>/paroles.git`

## 4. Launch Claude Code (1 min)

- Open the **Claude Code** panel (Claude icon in the sidebar), or type `claude` in the Git Bash terminal.
- First launch: log in through the browser.
- Type `/hooks` (expect 3 hooks) and `/agents` (expect 3 agents).
- If Claude says it can't find Git Bash: add `"env": {"CLAUDE_CODE_GIT_BASH_PATH": "C:\\Program Files\\Git\\bin\\bash.exe"}`
  to your user settings (`%USERPROFILE%\.claude\settings.json`).

## 5. Work: one session at a time

Open **`docs/prompts/phase-0.md`**. For each session:

1. `/clear`
2. **Plan mode**: press Shift+Tab until "plan mode" shows.
3. Paste the session prompt, read the plan, ask for changes if needed, then accept.
4. Let Claude work. The hooks format your code and run the checks automatically.
5. Check the **Done when** list yourself, then commit (Claude commits; you can also run `git log --oneline`).

Tonight: **Session 0.0 → 0.3** (orientation, Python backend, database + API, website).
Before session 0.2's checks: `cp .env.example .env` and set two passwords, letters and digits only: the owner's
(the same one in `POSTGRES_PASSWORD` and in `PAROLES_DATABASE_URL`) and the application role's (the same one in
`POSTGRES_APP_PASSWORD` and in `PAROLES_APP_DATABASE_URL`). Then `make db`, `make migrate`, `make seed`.
Result: `make db`, `make api` and `make web` running; http://localhost:8000/healthz and http://localhost:3000 respond.
Ports already taken, `503` on `/healthz`, or other Windows surprises: see `docs/ops/windows.md`.

## Where everything is

| Path | What |
|---|---|
| `CLAUDE.md` | Project rules that Claude Code reads every session |
| `.claude/` | Hooks (protection, formatting, checks), reviewer agents, `/step` `/adr` `/eval` commands |
| `docs/prompts/phase-0.md` | Prompts for the sessions tonight and this week |
| `docs/01…10-*.md` | Full framing document (architecture, roadmap, evaluation, legal, risks, licences): the single source of truth |
| `docs/adr/` | Architecture decisions (0001–0009) |
| `data/registry/` | Public figures and publishers (fill `persons.yaml` before session 0.8) |

## Common problems

| Symptom | Fix |
|---|---|
| `make`, `uv` or `pnpm` not found | Restart VS Code (PATH refresh). Still missing → rerun `setup-windows.ps1` |
| "Cannot connect to the Docker daemon" | Start Docker Desktop and wait for "Engine running" |
| Hook error `$'\r': command not found` | `sed -i 's/\r$//' .claude/hooks/*.sh` |
| `ports are not available` / `WinError 10013` | Port taken (often by a local PostgreSQL or a running `make api`): see `docs/ops/windows.md` |
| `/healthz` → `503` with the db running | `password authentication failed` in `docker compose logs db`: see `docs/ops/windows.md` |
| Very slow `pnpm install` or tests | Windows Security → Virus & threat protection → Exclusions → add `C:\code` |
| Claude drifts or the session gets long | Esc, `/clear`, paste the same prompt with "only do the first N bullets" |
