#!/usr/bin/env bash
# Checks that every tool needed for development is available (macOS or Linux).
# Usage: bash scripts/check-env.sh
set -u
ok=0; ko=0
check() {
  local name="$1"; shift
  # Keep the command's own exit status (a pipe into head would hide a failure).
  if out="$("$@" 2>&1)"; then
    printf '  [ok]   %-16s %s\n' "$name" "${out%%$'\n'*}"; ok=$((ok+1))
  else
    printf '  [FAIL] %-16s %s\n' "$name" "not found or not working"; ko=$((ko+1))
  fi
}
optional() {
  local name="$1"; shift
  if out="$("$@" 2>&1)"; then
    printf '  [ok]   %-16s %s\n' "$name" "${out%%$'\n'*}"
  else
    printf '  [--]   %-16s %s\n' "$name" "not installed (optional)"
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
optional claude      claude --version   # the VS Code extension brings its own
optional gh          gh --version

echo "Git settings:"
printf '  user.name=%s  user.email=%s\n' \
  "$(git config --global user.name)" "$(git config --global user.email)"

echo "Project:"
for f in CLAUDE.md .claude/settings.json .claude/hooks/protect-files.sh docs/05-roadmap.md docs/prompts/phase-0.md; do
  [ -f "$f" ] && echo "  [ok]   $f" || { echo "  [FAIL] $f missing (run from the project root)"; ko=$((ko+1)); }
done

echo
if [ "$ko" -eq 0 ]; then echo "All good ($ok checks)."
else echo "$ko problem(s). Fix them (see docs/ops/dev.md) and rerun."; exit 1; fi
