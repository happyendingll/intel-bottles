#!/usr/bin/env bash
#
# Publish a stage's bottles: merge the DSL into the homebrew-core fork, then upload the
# tarballs as release assets.
#
# Every (json, tarball) pair is verified before publishing. Bottles are not byte-reproducible,
# so when several jobs build the same shared dependency -- go is a build dep of gh, git-lfs,
# glab, rclone and more -- each produces a different tarball under the SAME filename. Merging
# those artifacts into one directory let `gh release upload --clobber` publish one build while
# `brew bottle --merge` recorded another's checksum, and the formula then failed to install
# with "Bottle reports different checksum". That corrupted 5 of the first 40 bottles.
#
# Artifacts are therefore downloaded unmerged (one directory per job) and reconciled here:
# a pair is published only if the tarball hashes to what its JSON claims, and a duplicate
# bottle keeps whichever verified copy is seen first.
#
# Filename gotcha (Homebrew/Library/Homebrew/bottle.rb):
#   Filename#to_s       -> "name--version.tag.bottle.tar.gz"  (what brew bottle writes)
#   Filename#url_encode -> "name-version.tag.bottle.tar.gz"   (what brew fetches)
# so assets upload with a SINGLE dash.

set -euo pipefail

: "${BOTTLE_DIR:?BOTTLE_DIR must be set}"
: "${RELEASE_TAG:?RELEASE_TAG must be set}"
: "${BOTTLES_REPO:?BOTTLES_REPO must be set}"
: "${EXPECTED_BOTTLE_TAG:?EXPECTED_BOTTLE_TAG must be set}"
: "${STAGE:=bottles}"

STAGING="$BOTTLE_DIR/.staged"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -n "${SNAPSHOT_CORE:-}" ]]; then
  python3 "$REPO_DIR/scripts/snapshot_recovery.py" prepare
else
  python3 "$REPO_DIR/scripts/stage_bottles.py"
fi
shopt -s nullglob
verified=("$STAGING"/*.bottle.json)
if [ "${#verified[@]}" -eq 0 ]; then
  # A planned missing wave with zero valid pairs is not a successful
  # publication. Do not unblock later waves or promote an empty batch.
  if [ "$STAGE" = llvm-single-stage ]; then
    echo "==> LLVM already bottled or no output"
    exit 0
  fi
  echo "no verified bottles for $STAGE; stopping publication" >&2
  exit 1
fi

cd "$STAGING"

# Count this verified batch against the latest Release before merging its bottle blocks.
# The selector updates staged JSON root_url when it rolls to the next numbered tag.
RELEASE_TAG="$(python3 "$REPO_DIR/scripts/roll_release.py" \
  --repo "$BOTTLES_REPO" --base-tag "$RELEASE_TAG" --staging "$STAGING")"

# Merge the bottle blocks into the fork first, while the tarballs still have their
# original names (brew validates against the json).
CORE_REPO="${SNAPSHOT_CORE:-$(brew --repo homebrew/core)}"
echo "==> merging bottle DSL into $CORE_REPO"
if [[ -n "${SNAPSHOT_CORE:-}" ]]; then
  python3 "$REPO_DIR/scripts/snapshot_recovery.py" merge
else
  brew bottle --merge --write --no-commit ./*.bottle.json
fi

for bottle in ./*.bottle.tar.gz; do
  url_name="$(basename "$bottle" | sed 's/--/-/')"
  if [ "$(basename "$bottle")" != "$url_name" ]; then
    mv "$bottle" "./$url_name"
  fi
done

if ! gh release view "$RELEASE_TAG" -R "$BOTTLES_REPO" >/dev/null 2>&1; then
  gh release create "$RELEASE_TAG" -R "$BOTTLES_REPO" \
    --title "Intel (x86_64) bottles" \
    --notes "Rolling release of macOS Intel bottles. Managed by CI; do not delete."
fi
echo "==> uploading $(ls ./*.bottle.tar.gz | wc -l | tr -d " ") asset(s)"
gh release upload "$RELEASE_TAG" ./*.bottle.tar.gz -R "$BOTTLES_REPO"

cd "$CORE_REPO"
if [ -n "$(git status --porcelain)" ]; then
  git add -A
  git commit -m "Intel bottles: $STAGE ($(date -u +%Y-%m-%d))"
  git push origin HEAD:refs/heads/intel-candidate
  echo "==> pushed bottle blocks to intel-candidate"
else
  echo "==> fork unchanged"
fi
