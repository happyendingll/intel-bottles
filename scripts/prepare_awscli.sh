#!/usr/bin/env bash
# Only GitHub's disposable Intel image ships these particular CLI symlinks.
set -euo pipefail
if [[ "${GITHUB_ACTIONS:-}" != true || "${RUNNER_ENVIRONMENT:-}" != github-hosted ||
      "${RUNNER_OS:-}/${RUNNER_ARCH:-}" != macOS/X64 ]]; then
  exit 0
fi
backup="$(mktemp -d "${RUNNER_TEMP:?}/awscli-links.XXXXXXXX")"
for tool in aws aws_completer; do
  path="/usr/local/bin/$tool"
  if [[ -L "$path" && "$(readlink "$path")" == "/usr/local/aws-cli/$tool" ]]; then
    mv "$path" "$backup/"
    echo "Isolated runner link $path in $backup"
  fi
done
python_formula="$(brew deps --direct awscli | grep -E '^python@3\.[0-9]+$' || true)"
[[ "$python_formula" =~ ^python@3\.[0-9]+$ ]] || exit 0
# Prepare Python first. The image may already link another Python and the
# conflicting framework links can prevent postinstall from bootstrapping pip.
if ! brew install --force-bottle "$python_formula"; then
  brew list --versions "$python_formula" >/dev/null
  brew link --overwrite "$python_formula"
fi
python="$(brew --prefix "$python_formula")/bin/${python_formula/@/}"
if ! "$python" -m pip --version; then
  brew link --overwrite "$python_formula"
  brew postinstall "$python_formula"
  "$python" -m pip --version
fi
