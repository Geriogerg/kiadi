#!/usr/bin/env bash
# Stop hook: before Claude ends its turn, run fast quality gates if code changed.
# Exit 2 => Claude must keep working and fix the reported failures.
# Guard against infinite loops with stop_hook_active (see Claude Code hooks docs).
set -uo pipefail

INPUT="$(cat)"
if [ "$(printf '%s' "$INPUT" | jq -r '.stop_hook_active // false')" = "true" ]; then
  exit 0
fi

ROOT="${CLAUDE_PROJECT_DIR:-.}"
cd "$ROOT" || exit 0

# Only run when there are uncommitted changes in code.
CHANGED="$(git status --porcelain -- backend/src backend/tests frontend/src 2>/dev/null)"
[ -z "$CHANGED" ] && exit 0

FAIL=0
REPORT=""

if echo "$CHANGED" | grep -q "backend/" && command -v uv >/dev/null 2>&1; then
  pushd backend >/dev/null || exit 0
  if ! OUT="$(uv run --quiet mypy src 2>&1)"; then FAIL=1; REPORT+=$'\n[mypy]\n'"$(echo "$OUT" | tail -25)"; fi
  if ! OUT="$(uv run --quiet lint-imports 2>&1)"; then FAIL=1; REPORT+=$'\n[import-linter]\n'"$(echo "$OUT" | tail -15)"; fi
  if ! OUT="$(uv run --quiet pytest -q -x -m 'not slow and not integration and not ml and not live and not stack' 2>&1)"; then
    FAIL=1; REPORT+=$'\n[pytest]\n'"$(echo "$OUT" | tail -30)"
  fi
  popd >/dev/null || exit 0
fi

if echo "$CHANGED" | grep -q "frontend/" && command -v pnpm >/dev/null 2>&1; then
  pushd frontend >/dev/null || exit 0
  if ! OUT="$(pnpm -s typecheck 2>&1)"; then FAIL=1; REPORT+=$'\n[tsc]\n'"$(echo "$OUT" | tail -20)"; fi
  popd >/dev/null || exit 0
fi

if [ "$FAIL" -ne 0 ]; then
  echo "Quality gates failed. Fix these before finishing (task is not done until they pass):$REPORT" >&2
  exit 2
fi
exit 0
