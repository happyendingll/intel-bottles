#!/usr/bin/env bash
# Put Homebrew/brew and the core tap into deterministic, current states on a CI runner.

set -euo pipefail
export HOMEBREW_NO_AUTO_UPDATE=1

if [ "${CI:-}" != "true" ] && [ "${ALLOW_LOCAL_PREPARE:-}" != "1" ]; then
  echo "refusing to replace local Homebrew checkouts outside disposable CI" >&2
  exit 1
fi
if [ "${GITHUB_ACTIONS:-}" = true ] && [ "${RUNNER_OS:-}/${RUNNER_ARCH:-}" != macOS/X64 ]; then
  echo "Intel bottles require a disposable macOS X64 runner" >&2
  exit 1
fi
: "${HOMEBREW_CORE_GIT_REMOTE:?HOMEBREW_CORE_GIT_REMOTE must be set}"

# The macos-15 runner image preinstalls azure-cli as a formula, but upstream
# migrated it to homebrew/cask. When `brew install` scans installed formulae,
# resolving that old rack now recurses in Formulary.tap_formula_name_type until
# Ruby raises SystemStackError. Hide the rack on disposable CI runners before
# any build uses the updated core tap. No pipeline job needs the Azure CLI.
if [ "${CI:-}" = "true" ]; then
  AZURE_CLI_RACK="$(brew --cellar)/azure-cli"
  if [ -d "$AZURE_CLI_RACK" ]; then
    : "${RUNNER_TEMP:?RUNNER_TEMP must be set on CI}"
    mkdir -p "$RUNNER_TEMP/removed-homebrew-racks"
    mv "$AZURE_CLI_RACK" "$RUNNER_TEMP/removed-homebrew-racks/azure-cli"
    echo "removed migrated azure-cli formula from the runner Cellar"
  fi
fi

# Runner images can lag behind homebrew-core. For example, core started using
# Formula#python3 before the macos-15 image's bundled brew contained that helper.
# Update brew itself without `brew update`, whose stash/pop of local tap changes can
# leave formulae containing unresolved conflict markers.
BREW_REPO="$(brew --repository)"
git -C "$BREW_REPO" fetch --quiet --force --tags origin
LATEST_BREW_TAG="$(git -C "$BREW_REPO" tag --list --sort=-version:refname | sed -n '1p')"
if [ -z "$LATEST_BREW_TAG" ]; then
  echo "could not determine the latest Homebrew release tag" >&2
  exit 1
fi
git -C "$BREW_REPO" checkout -q -f -B stable "refs/tags/$LATEST_BREW_TAG"

# A failed "brew tap" used to be swallowed, leaving no core directory. Fetch
# one explicit ref directly. A partially initialised tap is safe to retry.
CORE_REPO="$(brew --repo homebrew/core)"
branch="${CORE_BRANCH:-main}"
case "$branch" in
  main|intel-candidate) ;;
  *) echo "Unexpected core branch: $branch" >&2; exit 1 ;;
esac
if [ ! -d "$CORE_REPO/.git" ]; then
  git init -q "$CORE_REPO"
fi
if git -C "$CORE_REPO" remote get-url origin >/dev/null 2>&1; then
  git -C "$CORE_REPO" remote set-url origin "$HOMEBREW_CORE_GIT_REMOTE"
else
  git -C "$CORE_REPO" remote add origin "$HOMEBREW_CORE_GIT_REMOTE"
fi
git -C "$CORE_REPO" fetch --quiet --no-tags --depth=1 origin \
  "+refs/heads/$branch:refs/remotes/origin/$branch"
git -C "$CORE_REPO" remote set-head origin "$branch"
git -C "$CORE_REPO" checkout -q -f -B "$branch" "origin/$branch"
if [ ! -d "$CORE_REPO/Formula" ]; then
  echo "Missing Formula directory on $branch" >&2
  exit 1
fi

if [ "$branch" = intel-candidate ]; then
  expected="$(cat "$(dirname "$0")/../candidate.txt")"
  if [ "$expected" != "$(git -C "$CORE_REPO" rev-parse HEAD)" ]; then
    echo "Candidate and manifest HEAD disagree. Sync before retrying." >&2
    exit 1
  fi
fi

echo "Homebrew: $(brew --version | sed -n '1p') ($(git -C "$BREW_REPO" rev-parse --short HEAD))"
echo "core tap: $CORE_REPO ($(git -C "$CORE_REPO" rev-parse --short HEAD))"
