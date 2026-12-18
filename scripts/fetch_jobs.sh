#!/usr/bin/env bash
# Keep retries from concatenating a failed partial response with a good one.
set -euo pipefail
dest="${1:?specify output path}"
for attempt in 1 2 3; do
  if gh api --paginate --slurp \
      "repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID/jobs?per_page=30" > "$dest"; then
    exit 0
  fi
  if [ "$attempt" -lt 3 ]; then sleep 10; fi
done
exit 1
