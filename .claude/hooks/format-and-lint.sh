#!/usr/bin/env bash
# PostToolUse hook (Edit|Write): format + autofix the edited file, report remaining lint errors to Claude.
# Exit 2 with stderr => Claude sees the problems and can fix them. Never blocks on tooling absence.
set -uo pipefail

INPUT="$(cat)"
FILE_PATH="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // empty')"
# Windows (Git Bash): normalize C:\path\to\file -> C:/path/to/file so patterns match
FILE_PATH="${FILE_PATH//\\//}"
# Windows: ruff only matches per-file-ignores when the drive letter is uppercase (d:/x -> D:/x)
[[ "$FILE_PATH" =~ ^[a-z]:/ ]] && FILE_PATH="${FILE_PATH^}"
[ -z "$FILE_PATH" ] || [ ! -f "$FILE_PATH" ] && exit 0
ROOT="${CLAUDE_PROJECT_DIR:-.}"

case "$FILE_PATH" in
  *.py)
    command -v uv >/dev/null 2>&1 || exit 0
    cd "$ROOT/backend" 2>/dev/null || exit 0
    uv run --quiet ruff format "$FILE_PATH" >/dev/null 2>&1
    OUT="$(uv run --quiet ruff check --fix --output-format concise "$FILE_PATH" 2>&1)"
    if [ $? -ne 0 ]; then
      echo "ruff found issues in $FILE_PATH:" >&2
      echo "$OUT" | head -40 >&2
      exit 2
    fi ;;
  *.ts|*.tsx)
    command -v pnpm >/dev/null 2>&1 || exit 0
    cd "$ROOT/frontend" 2>/dev/null || exit 0
    pnpm exec prettier --write "$FILE_PATH" >/dev/null 2>&1
    OUT="$(pnpm exec eslint --fix "$FILE_PATH" 2>&1)"
    if [ $? -ne 0 ]; then
      echo "eslint found issues in $FILE_PATH:" >&2
      echo "$OUT" | head -40 >&2
      exit 2
    fi ;;
esac
exit 0
