"""Exercise the actual shell writers with disposable Git remotes and a tiny mock brew."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from promote_stable import git


class PipelineTests(unittest.TestCase):
    def test_candidate_sync_then_atomic_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            project = temp / "intel-bottles"
            project.mkdir()
            shutil.copytree(ROOT / "scripts", project / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(ROOT / "refresh-policy.json", project)
            (project / "refresh-state.json").write_text("{}")
            (project / "manifest").mkdir()
            # Use a single held item without a usable prior bottle.
            (project / "manifest/leaf--1.sequoia.bottle.json").write_text(json.dumps({"leaf": {
                "formula": {"name": "leaf", "pkg_version": "1",
                            "tap_git_path": "Formula/l/leaf.rb", "tap_git_revision": "1234"},
                "bottle": {"root_url": "https://example.com/releases/download/bottles",
                           "tags": {"sequoia": {"sha256": "old"}}},
            }}))
            core = temp / "tap"
            brew = temp / "homebrew"
            remote = temp / "fork.git"
            upstream = temp / "upstream"
            for repo in (brew, upstream):
                repo.mkdir()
                git(repo, "init", "-q", "-b", "main")
                git(repo, "config", "user.name", "Test")
                git(repo, "config", "user.email", "test@example.invalid")
                (repo / "README").write_text("baseline")
                git(repo, "add", ".")
                git(repo, "commit", "-q", "-m", "baseline")
            git(brew, "tag", "7.0.0")
            git(brew, "remote", "add", "origin", brew.as_uri())
            for name, cls in (("jfrog-cli", "JfrogCli"), ("roadrunner", "Roadrunner")):
                path = upstream / f"Formula/{name[0]}/{name}.rb"
                path.parent.mkdir(parents=True)
                path.write_text(f'class {cls} < Formula\n  url "https://example.com/foo"\n'
                                f'  sha256 "{"a" * 64}"\nend\n')
            jdk = upstream / "Formula/o/openjdk.rb"
            jdk.parent.mkdir()
            jdk.write_text('  url "https://github.com/openjdk/jdk27u/example"\n'
                           '  on_macos do\n    depends_on xcode: :build # for metal\n  end\n'
                           '  resource "boot-jdk" do\n      on_intel do\n'
                           '        url "example_macos-x64_bin.tar.gz"\n    on_linux do\n')
            leaf = upstream / "Formula/l/leaf.rb"
            leaf.parent.mkdir()
            leaf.write_text("v1")
            (upstream / ".github").mkdir()
            (upstream / ".github/frozen").write_text("old")
            (upstream / "Aliases").mkdir()
            (upstream / "Aliases/other").write_text("unrelated")
            git(upstream, "add", ".")
            git(upstream, "commit", "-q", "-m", "stable")
            git(temp, "clone", "--bare", "-q", str(upstream), str(remote))
            stable = git(remote, "rev-parse", "main")
            leaf.write_text("v2")
            (upstream / ".github/frozen").write_text("modified upstream")
            git(upstream, "commit", "-qam", "upgrade")
            fake = temp / "brew"
            fake.write_text("""#!/bin/bash
set -eu
case "$1" in
  --repository) echo "$MOCK_BREW";;
  --repo) echo "$MOCK_CORE";;
  --cellar) echo "$MOCK_BREW/Cellar";;
  --version) echo "homebrew test";;
  ruby) if [ "$2" = "-e" ]; then printf 'leaf\\tneeds\\t2\\t\\n'; fi;;
  *) echo "unexpected command $*" >&2; exit 1;;
esac
""")
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f"{temp}:{os.environ['PATH']}", CI="true", GITHUB_ACTIONS="false",
                       GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                       GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
                       GIT_ALLOW_PROTOCOL="file", MOCK_CORE=str(core), MOCK_BREW=str(brew),
                       FORK_REPO="test/homebrew-core", HOMEBREW_CORE_GIT_REMOTE=remote.as_uri(),
                       RUNNER_TEMP=directory, CORE_BRANCH="main")

            def run(*args):
                result = subprocess.run(args, cwd=project, env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")

            run("./scripts/prepare_homebrew.sh")
            git(core, "remote", "add", "upstream", upstream.as_uri())
            run("./scripts/sync_fork.sh")
            self.assertEqual(git(remote, "rev-parse", "main"), stable)
            self.assertEqual(git(remote, "show", "intel-candidate:Formula/l/leaf.rb"), "v2")
            self.assertEqual(git(remote, "show", "intel-candidate:.github/frozen"), "old")
            self.assertIn("\nleaf\n", (project / "targets.txt").read_text())
            candidate = git(remote, "rev-parse", "intel-candidate")
            run("./scripts/sync_fork.sh")
            self.assertEqual(git(remote, "rev-parse", "intel-candidate"), candidate)
            (project / "candidate.txt").write_text(candidate)
            env["CORE_BRANCH"] = "intel-candidate"
            run("./scripts/prepare_homebrew.sh")
            run(sys.executable, "scripts/promote_stable.py", str(core), "--publish")
            self.assertEqual(git(remote, "rev-parse", "main^"), stable)
            self.assertEqual(git(remote, "show", "main:Formula/l/leaf.rb"), "v2")
            self.assertEqual(git(remote, "show", "main:.github/frozen"), "old")
            self.assertEqual(git(remote, "rev-parse", "intel-candidate"), candidate)
