#!/usr/bin/env bash
# Call only from a writer workflow with a fresh checkout of main. A non-fast-
# forward must fail closed. Rebasing a stale manifest snapshot can undo a push.
set -euo pipefail
message="${1:?supply a commit message and paths}"
shift
[ "$#" -gt 0 ]
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git diff --cached --quiet; then
  echo "refusing to commit files staged by another step" >&2
  exit 1
fi
git add -A -- "$@"
if ! git diff --cached --quiet; then
  git commit -m "$message ($(date -u +%Y-%m-%d))"
  ./scripts/retry.sh git push origin HEAD:main
fi
