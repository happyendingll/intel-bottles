#!/usr/bin/env bash
#
# Build and bottle one root formula plus everything under it that still needs a bottle.
#
# Dependencies are NOT inherited as --build-bottle installs (Homebrew's install_dependency
# constructs its FormulaInstaller without build_bottle:, so `brew bottle` would refuse them
# with "Formula was not installed with --build-bottle"). So we walk the chain in topological
# order and install each formula we intend to bottle explicitly.
#
# Anything that already has a usable bottle is left alone and simply poured by brew.
#
# Written for bash 3.2 -- macOS runners have no mapfile.

set -euo pipefail

ROOT="${1:?usage: build_root.sh <formula>}"

# This script UNINSTALLS and rebuilds formulae, which is destructive on a real machine.
# It is only ever meant to run on a throwaway CI runner.
if [ "${CI:-}" != "true" ] && [ "${ALLOW_LOCAL_BUILD:-}" != "1" ]; then
  echo "refusing to run: build_root.sh uninstalls and rebuilds formulae and is intended" >&2
  echo "for a disposable CI runner. Set ALLOW_LOCAL_BUILD=1 only if you truly mean it." >&2
  exit 1
fi
: "${BOTTLE_ROOT_URL:?BOTTLE_ROOT_URL must be set}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="${BOTTLE_OUT_DIR:-$PWD/bottles}"
mkdir -p "$OUT_DIR"

# Formula names never contain whitespace, so word splitting is safe and keeps this bash-3 clean.
# Hard wall-clock limit for a single fetch attempt. The base macOS system has no
# timeout(1), so use coreutils' when present and a watchdog otherwise.
FETCH_LIMIT_SECONDS="${FETCH_LIMIT_SECONDS:-1200}"

prefetch_gnu_source() {
  local formula="$1" metadata direct_url expected cache_path partial actual

  # ftpmirror.gnu.org is a redirector and intermittently returns 502 or selects a
  # mirror that never answers GitHub-hosted runners. Prefer GNU's own archive for
  # these sources, then let `brew fetch` verify and consume the populated cache.
  metadata="$(brew info --json=v2 "$formula")"
  direct_url="$(printf '%s' "$metadata" | python3 -c '
import json, sys
url = json.load(sys.stdin)["formulae"][0]["urls"]["stable"]["url"]
if url.startswith("https://ftpmirror.gnu.org/gnu/"):
    print(url.replace("https://ftpmirror.gnu.org", "https://ftp.gnu.org", 1))
')"
  [ -n "$direct_url" ] || return 0

  expected="$(printf '%s' "$metadata" | python3 -c '
import json, sys
print(json.load(sys.stdin)["formulae"][0]["urls"]["stable"]["checksum"])
')"
  cache_path="$(brew --cache --build-from-source "$formula")"
  partial="${cache_path}.partial.$$"
  mkdir -p "$(dirname "$cache_path")"

  echo "    prefetching GNU source directly: $direct_url"
  if ! "${BOTTLE_BUILD_CURL:-curl}" --fail --location --connect-timeout 15 --max-time 300 --retry 2 \
      --output "$partial" "$direct_url"; then
    echo "    direct GNU prefetch failed; falling back to brew fetch" >&2
    rm -f "$partial"
    return 0
  fi

  actual="$(shasum -a 256 "$partial" | cut -d' ' -f1)"
  if [ "$actual" != "$expected" ]; then
    echo "    direct GNU source checksum mismatch; refusing cached file" >&2
    rm -f "$partial"
    return 1
  fi
  mv "$partial" "$cache_path"
}

fetch_with_limit() {
  local limit="$1" formula="$2"
  if command -v gtimeout >/dev/null 2>&1; then
    gtimeout "$limit" brew fetch --deps --build-bottle "$formula"
  elif command -v timeout >/dev/null 2>&1; then
    timeout "$limit" brew fetch --deps --build-bottle "$formula"
  else
    brew fetch --deps --build-bottle "$formula" &
    local pid=$! rc=0
    ( sleep "$limit"; kill -TERM "$pid" 2>/dev/null ) >/dev/null 2>&1 &
    local watchdog=$!
    wait "$pid" || rc=$?
    kill -TERM "$watchdog" 2>/dev/null || true
    return "$rc"
  fi
}

TODO="$(python3 "$SCRIPT_DIR/filter_unbottled.py" --root "$ROOT")"
if [ -z "$TODO" ]; then
  echo "==> $ROOT: already bottled, nothing to do"
  exit 0
fi

# Homebrew filters DEVELOPER_DIR in build subprocesses. On disposable hosted
# machines set the actual active developer path too. Never use sudo on a local
# or self-hosted Mac. Prefer a runner's existing Swift 6.2+ installation.
if grep -Eq '^(swift-protobuf|protoc-gen-grpc-swift|swiftly|swiftdraw|xcresultparser)$' <<< "$TODO"; then
  if ! xcrun swift --version | grep -Eq 'Swift version (6\.([2-9]|[1-9][0-9]+)|[7-9]\.)'; then
    xcode_app="$(python3 - <<'PY'
from pathlib import Path
import re
paths = [p for p in Path("/Applications").glob("Xcode_26*.app")
         if re.fullmatch(r"Xcode_26(?:\.\d+)*\.app", p.name) and (p / "Contents/Developer").is_dir()]
if not paths:
    raise SystemExit("Xcode 26 is missing")
print(max(paths, key=lambda p: tuple(map(int, p.stem.split("_")[1].split(".")))))
PY
)"
    export DEVELOPER_DIR="$xcode_app/Contents/Developer"
    if [ "${RUNNER_ENVIRONMENT:-}" = github-hosted ] && [ "${GITHUB_ACTIONS:-}" = true ]; then
      sudo -n /usr/bin/xcode-select --switch "$DEVELOPER_DIR"
    fi
  fi
  swift_version="$(xcrun swift --version)"
  echo "selected $(xcode-select -p): $swift_version"
  if ! grep -Eq 'Swift version (6\.([2-9]|[1-9][0-9]+)|[7-9]\.)' <<< "$swift_version"; then
    echo "selected Xcode does not provide Swift 6.2 or newer" >&2
    exit 1
  fi
fi
if grep -Fxq swift-protobuf <<< "$TODO"; then
  swift_protobuf_formula="$(brew --repo homebrew/core)/Formula/s/swift-protobuf.rb"
  python3 "$SCRIPT_DIR/patch_swift_protobuf_xcode.py" "$swift_protobuf_formula"
  brew ruby -- -c "$swift_protobuf_formula"
  git -C "$(brew --repo homebrew/core)" diff --check -- Formula/s/swift-protobuf.rb
  if brew deps --formula --include-build swift-protobuf | grep -Fxq swift; then
    echo "Swift remains in the build chain after selecting Xcode 26" >&2
    exit 1
  fi
fi

if [ "${CI:-}" = true ]; then
  # Keep downloads independent of the Homebrew libraries being rebuilt.
  python3 "$SCRIPT_DIR/patch_brew_system_curl.py" \
    "$(brew --repository)/Library/Homebrew/utils/curl.sh"
  # bin/brew filters the environment before running the curl selector.
  export HOMEBREW_INTEL_BOTTLES_SYSTEM_CURL=1
  BOTTLE_BUILD_CURL=/usr/bin/curl
  # The runner's unrelated preinstalled packages are outside this build chain.
  export HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1
  actual_curl="$(brew ruby -e 'puts Utils::Curl.curl_path')"
  if [ "$actual_curl" != "$BOTTLE_BUILD_CURL" ]; then
    echo "expected Homebrew downloads to use $BOTTLE_BUILD_CURL, got $actual_curl" >&2
    exit 1
  fi
  echo "Homebrew downloads use $actual_curl"
fi

echo "==> $ROOT: building $(echo "$TODO" | wc -l | tr -d ' ') formula(e) in dependency order"
echo "$TODO" | sed 's/^/      /'

# LLVM can be an unbottled dependency of another root (notably rust). Apply the
# same non-PGO patch whenever this job will actually build LLVM from source.
# Checking only the matrix root misses that case and can exceed the runner's
# 350-minute job limit while Homebrew performs its multi-stage PGO build.
if [ "${LLVM_SINGLE_STAGE:-false}" = "true" ] && grep -Fxq llvm <<< "$TODO"; then
  llvm_formula="$(brew --repo homebrew/core)/Formula/l/llvm.rb"
  python3 "$SCRIPT_DIR/patch_llvm_single_stage.py" "$llvm_formula"
  brew ruby -- -c "$llvm_formula"
  git -C "$(brew --repo homebrew/core)" diff --check -- Formula/l/llvm.rb
  git -C "$(brew --repo homebrew/core)" diff -- Formula/l/llvm.rb
fi

# A manual build may run before the next sync commits the Intel Boot JDK fix to
# the fork. Patch this job's disposable tap when openjdk is in its build chain.
if grep -Fxq openjdk <<< "$TODO"; then
  openjdk_formula="$(brew --repo homebrew/core)/Formula/o/openjdk.rb"
  python3 "$SCRIPT_DIR/patch_openjdk_boot_jdk.py" "$openjdk_formula"
  brew ruby -- -c "$openjdk_formula"
  git -C "$(brew --repo homebrew/core)" diff --check -- Formula/o/openjdk.rb
fi

cd "$OUT_DIR"

for formula in $TODO; do
  echo "bottle build started: $formula"
  echo "::group::build $formula"
  df -h / | tail -1

  case "$formula" in
    acl2|opensearch|ffmpeg-full)
      recipe="$(brew --repo homebrew/core)/Formula/${formula:0:1}/$formula.rb"
      python3 "$SCRIPT_DIR/patch_intel_build.py" "$recipe"
      brew ruby -- -c "$recipe"
      ;;
    awscli) bash "$SCRIPT_DIR/prepare_awscli.sh" ;;
  esac
  prefetch_gnu_source "$formula"

  # Download and verify the formula source plus every dependency source/bottle before
  # uninstalling the runner's existing formula. `brew install` may still need to fetch a
  # missing or updated build dependency even after the root source itself is cached.
  # Some preinstalled tools are linked to formulae we rebuild: Homebrew's curl depends on
  # libnghttp2, libnghttp3, and libngtcp2. Removing one before `brew fetch` makes curl fail
  # to start with a missing dylib and causes every downstream root to repeat the failure.
  # Keeping the old keg through fetch also leaves the runner usable when all retries fail.
  # Apply a hard wall-clock limit to each attempt.
  #
  # This loop previously had no time bound and nearly destroyed a whole run: gmp's
  # mirrors stalled, each `brew fetch --retry` sat for ~2.5 hours before failing, and
  # four attempts burned 5+ hours. qemu then built fine in 15 minutes and was killed 3
  # minutes later by timeout-minutes. A retry meant to protect long builds is worthless
  # unless each attempt is bounded, so cap the attempt and try fewer times.
  fetched=0
  fetchlog="$(mktemp)"
  for attempt in 1 2 3; do
    # Stream to the console AND capture, so a long download shows progress instead of
    # looking hung. Redirecting to a file alone made gcc sit silent for minutes with no
    # indication it was doing anything. pipefail makes the fetch's exit status win here.
    if fetch_with_limit "$FETCH_LIMIT_SECONDS" "$formula" 2>&1 | tee "$fetchlog"; then
      fetched=1
      break
    fi

    if grep -Eiq 'reports different checksum|SHA-?256 mismatch|checksum mismatch' "$fetchlog"; then
      echo "checksum mismatch; refusing to retry the same source" >&2
      exit 1
    fi

    # Some formulae pull resources with tools the runner image does not ship -- netpbm
    # fetches its documentation over svn. Homebrew names exactly what is missing, so
    # install it and retry immediately rather than backing off against a fixed problem.
    missing="$(sed -n 's/.*You must: brew install \([A-Za-z0-9@._+-]*\).*/\1/p' "$fetchlog" | head -1)"
    if [ -n "$missing" ]; then
      echo "    fetch needs $missing, installing it and retrying"
      brew install "$missing" || true
      continue
    fi

    if [ "$attempt" != 3 ]; then
      echo "    fetch attempt $attempt failed or exceeded ${FETCH_LIMIT_SECONDS}s; backing off 30s"
      sleep 30
    fi
  done
  if [ "$fetched" != 1 ]; then
    echo "    could not download sources for $formula" >&2
    exit 1
  fi

  # `brew reinstall` has no --build-bottle flag, so anything already present (GitHub's
  # runner image ships a fair few formulae preinstalled) has to be removed before install;
  # otherwise `brew install` no-ops and `brew bottle` refuses the formula. Do this only
  # after fetch has populated and verified Homebrew's cache so removing a networking
  # library cannot break the download that is needed to rebuild it.
  if brew list --formula --versions "$formula" >/dev/null 2>&1; then
    echo "    sources cached; removing installed formula so it can be rebuilt for bottling"
    brew uninstall --ignore-dependencies --force "$formula"
  fi

  # GitHub's macOS image ships its own Python and friends in /usr/local, so pouring a
  # dependency (python@3.13, say) can fail at the link step with "Target already exists"
  # -- brew then exits non-zero even though the formula we care about built fine. That is
  # what killed pygobject3: it printed its own success line and still failed the job.
  # Force the links and retry once rather than losing a build to a preinstalled file.
  install_log="$(mktemp)"
  if ! brew install --build-bottle --display-times "$formula" 2>&1 | tee "$install_log"; then
    if ! grep -Eiq "Target .*already exists|Could not symlink|brew link.*(step|failed)" "$install_log"; then
      exit 1
    fi
    echo "    install failed; forcing dependency links and retrying once"
    for dep in $(brew deps --formula --include-build "$formula") "$formula"; do
      brew link --overwrite --force "$dep" >/dev/null 2>&1 || true
    done
    brew install --build-bottle --display-times "$formula"
  fi

  rm -f "$install_log" "$fetchlog"
  brew bottle --json --no-rebuild --root-url "$BOTTLE_ROOT_URL" "$formula"
  echo "::endgroup::"
done

echo "==> $ROOT: produced"
ls -la "$OUT_DIR"
