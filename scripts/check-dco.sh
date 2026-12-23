#!/bin/sh
# CI, pull requests only: every commit a pull request brings carries a Developer Certificate of
# Origin sign-off by its author, "Signed-off-by: Name <address>" with the author's address
# (`git commit -s`). Merge commits are left out. CONTRIBUTING.md, ADR-0038.
# Usage: scripts/check-dco.sh BASE HEAD (the commits of HEAD that BASE does not have).
set -eu

if [ "$#" -ne 2 ]; then
  echo "usage: $0 BASE HEAD" >&2
  exit 2
fi

status=0
count=0
for commit in $(git rev-list --no-merges "$1..$2"); do
  count=$((count + 1))
  author="$(git log -1 --format='%ae' "$commit")"
  # The values of the commit's Signed-off-by trailers, one per line: "Name <address>".
  if ! git log -1 --format='%(trailers:key=Signed-off-by,valueonly)' "$commit" |
    grep -qiF "<$author>"; then
    # The subject only: the address is public in the commit, but not repeated in the log.
    echo "$(git log -1 --format='%h %s' --abbrev=12 "$commit"): no Signed-off-by from its author" >&2
    status=1
  fi
done

if [ "$status" -ne 0 ]; then
  echo "Sign off each commit with \`git commit -s\` (\`git rebase --signoff $1\` for those already made): CONTRIBUTING.md." >&2
  exit "$status"
fi
echo "$count commits signed off by their authors."
