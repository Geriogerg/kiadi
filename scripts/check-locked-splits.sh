#!/bin/sh
# Pre-commit hook: refuse a commit that changes, deletes or renames a locked test split
# (evals/datasets/<version>/test.jsonl or its LOCK.json). Adding a new version is allowed.
# docs/07-evaluation.md §7.1: the test split is evaluated once per major system version.
set -eu

status=0
# --no-renames: a rename shows as a deletion, which is refused.
changes="$(git diff --cached --name-status --no-renames)"
old_ifs="$IFS"
IFS='
'
for line in $changes; do
  kind="$(printf '%s' "$line" | cut -f1)"
  path="$(printf '%s' "$line" | cut -f2)"
  case "$path" in
    evals/datasets/*/test.jsonl | evals/datasets/*/LOCK.json)
      if [ "$kind" != "A" ]; then
        echo "Locked: $path cannot be changed or removed. Make a new version of the set instead (docs/07-evaluation.md)." >&2
        status=1
      fi
      ;;
  esac
done
IFS="$old_ifs"
exit "$status"
