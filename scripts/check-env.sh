#!/usr/bin/env bash
# Checks that every tool needed for Phase 0 is available (Git Bash on Windows, or Linux/macOS).
# Usage: bash scripts/check-env.sh
set -u
ok=0; ko=0
check() {
  local name="$1"; shift
  if out="$("$@" 2>&1 | head -1)"; then
    printf '  [ok]   %-16s %s\n' "$name" "$out"; ok=$((ok+1))
  else
    printf '  [FAIL] %-16s %s\n' "$name" "not found or not working"; ko=$((ko+1))
  fi
}
echo "Tools:"
check git            git --version
check docker         docker --version
check "docker engine" docker info --format '{{.ServerVersion}}'
check "docker compose" docker compose version
check uv             uv --version
check "python 3.13"  uv python find 3.13
check node           node --version
check pnpm           pnpm --version
check jq             jq --version
check make           make --version
check claude         claude --version

echo "Git settings:"
printf '  user.name=%s  user.email=%s  core.autocrlf=%s\n' \
  "$(git config --global user.name)" "$(git config --global user.email)" "$(git config --global core.autocrlf)"

echo "Project:"
for f in CLAUDE.md .claude/settings.json .claude/hooks/protect-files.sh docs/05-roadmap.md docs/prompts/phase-0.md; do
  [ -f "$f" ] && echo "  [ok]   $f" || { echo "  [FAIL] $f missing (run from the project root)"; ko=$((ko+1)); }
done
if grep -q $'\r' .claude/hooks/*.sh 2>/dev/null; then
  echo "  [FAIL] hook scripts have CRLF line endings -> run: sed -i 's/\r$//' .claude/hooks/*.sh"; ko=$((ko+1))
fi

echo
if [ "$ko" -eq 0 ]; then echo "All good ($ok checks). Open Claude Code and paste Session 0.0 from docs/prompts/phase-0.md"
else echo "$ko problem(s). Fix them (see START-HERE.md) and rerun."; exit 1; fi
