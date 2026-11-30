#!/usr/bin/env bash
# One-time: initialise git, make the first commit, create the Phase 0 branch, optionally add the GitHub remote.
# Usage: bash scripts/init-repo.sh [git@github.com:<you>/paroles.git]
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d .git ]; then
  git init -b main
fi
sed -i 's/\r$//' .claude/hooks/*.sh scripts/*.sh 2>/dev/null || true
chmod +x .claude/hooks/*.sh scripts/*.sh 2>/dev/null || true
git add -A
git commit -m "docs: initial framing kit and Claude Code setup" || echo "(nothing to commit)"
git switch -c phase0/bootstrap 2>/dev/null || git switch phase0/bootstrap

if [ "${1:-}" != "" ]; then
  git remote get-url origin >/dev/null 2>&1 || git remote add origin "$1"
  git push -u origin main
  git push -u origin phase0/bootstrap
fi
echo "Repository ready on branch $(git branch --show-current)."
