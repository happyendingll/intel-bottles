#!/usr/bin/env bash
set -euo pipefail
: "${STAGE:?missing build stage}"
shopt -s nullglob
for new in bottles/.staged/*.bottle.json; do
  base="$(basename "$new")"
  formula="${base%%--*}"
  for old in manifest/"$formula"--*.bottle.json; do
    [ "$(basename "$old")" = "$base" ] || rm -- "$old"
  done
  cp "$new" manifest/
done
git -C "${SNAPSHOT_CORE:-$(brew --repo homebrew/core)}" rev-parse HEAD > candidate.txt
./scripts/record_changes.sh "manifest: $STAGE" manifest/ candidate.txt
