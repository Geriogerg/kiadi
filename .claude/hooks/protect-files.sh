#!/usr/bin/env bash
# PreToolUse hook (Edit|Write): block edits to secrets, locked eval test splits,
# generated API client and already-applied migrations. Exit 2 = block, stderr is fed back to Claude.
set -euo pipefail

INPUT="$(cat)"
FILE_PATH="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // empty')"
# Windows (Git Bash): normalize C:\path\to\file -> C:/path/to/file so patterns match
FILE_PATH="${FILE_PATH//\\//}"
[ -z "$FILE_PATH" ] && exit 0

case "$FILE_PATH" in
  */.env|*/.env.*)
    [[ "$FILE_PATH" == *".env.example" ]] && exit 0
    echo "Blocked: never write secrets files ($FILE_PATH). Edit .env.example with placeholders instead." >&2
    exit 2 ;;
  */evals/datasets/*/test.jsonl)
    echo "Blocked: $FILE_PATH is a LOCKED test split. Create a new dataset version instead (see docs/07-evaluation.md)." >&2
    exit 2 ;;
  */frontend/src/lib/api/*)
    echo "Blocked: $FILE_PATH is generated. Change the backend schema and run 'make gen-api'." >&2
    exit 2 ;;
  */backend/migrations/versions/*.py)
    # Allow creating new migrations, block editing migrations already committed to git.
    if [ -f "$FILE_PATH" ] && git -C "$CLAUDE_PROJECT_DIR" ls-files --error-unmatch "$FILE_PATH" >/dev/null 2>&1; then
      echo "Blocked: $FILE_PATH is a committed migration. Create a new Alembic revision instead." >&2
      exit 2
    fi ;;
esac
exit 0
