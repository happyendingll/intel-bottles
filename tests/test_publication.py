import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from promote_stable import can_hold, git, matches, stable_tree
from prune_release_assets import verify_fork_references
from replay_bottles import reusable, previous_sources
from snapshot_recovery import prepare, write_blocks, merged
from stage_bottles import changed_formulae, read_pair, stage, verify_source


REPO = "owner/intel-bottles"
URL = f"https://github.com/{REPO}/releases/download/bottles"
DAY = date(2026, 12, 18)
SHA = hashlib.sha256(b"binary").hexdigest()
SOURCE = f'  bottle do\n    root_url "{URL}"\n    sha256 cellar: :any, sequoia: "{SHA}"\n  end\n'
POLICY = {"daily": ["curl"], "frequent": [], "manual": [], "max_hold_days": 14}


def item(revision="1" * 40):
    return {
        "formula": {"name": "leaf", "pkg_version": "1", "tap_git_path": "Formula/l/leaf.rb",
                    "path": "Library/Taps/homebrew/homebrew-core/Formula/l/leaf.rb",
                    "tap_git_revision": revision, "tap_git_remote": "https://github.com/owner/homebrew-core"},
        "bottle": {"root_url": URL, "tags": {"sequoia": {
            "local_filename": "leaf--1.sequoia.bottle.tar.gz", "filename": "leaf-1.sequoia.bottle.tar.gz",
            "sha256": SHA, "tab": {"arch": "x86_64", "runtime_dependencies": []}}}},
    }


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.core = self.repo / "core"
        self.formula = self.core / "Formula/l/leaf.rb"
        self.formula.parent.mkdir(parents=True)
        (self.core / "Aliases").mkdir()
        (self.core / "Aliases/other").write_text("unrelated")
        git(self.core, "init", "-q", "-b", "main")
        git(self.core, "config", "user.name", "Test")
        git(self.core, "config", "user.email", "test@example.invalid")
        self.formula.write_text(SOURCE)
        self.commit("stable")
        self.base = git(self.core, "rev-parse", "HEAD")
        git(self.core, "update-ref", "refs/remotes/origin/main", self.base)
        git(self.core, "checkout", "-q", "-b", "intel-candidate")
        self.formula.write_text("new formula without a bottle\n")
        self.commit("candidate")
        (self.repo / "refresh-policy.json").write_text(json.dumps(POLICY))
        (self.repo / "refresh-state.json").write_text('{"pending":{"leaf":"2026-12-16"}}')
        (self.repo / "targets.txt").write_text("leaf\n")
        self.active = self.repo / "manifest"
        self.active.mkdir()
        (self.active / "leaf--1.sequoia.bottle.json").write_text(json.dumps({"leaf": item()}))

    def commit(self, message):
        git(self.core, "add", "-A")
        git(self.core, "commit", "-q", "-m", message)
        (self.repo / "candidate.txt").write_text(git(self.core, "rev-parse", "HEAD"))

    def pair(self, name="artifact"):
        path = self.repo / "batch" / name / "leaf--1.sequoia.bottle.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"leaf": item(git(self.core, "rev-parse", "HEAD"))}))
        path.with_suffix(".tar.gz").write_bytes(b"binary")
        return path

    def test_exact_recovery_requires_snapshot_and_plan(self):
        self.formula.write_text('  bottle do\n    sha256 arm64_sonoma: "hash"\n  end\n')
        self.commit("planned")
        batch = self.repo / "batch"
        path = self.pair("bottles-wave0-leaf")
        data = json.loads(path.read_text())
        data["leaf"]["bottle"].update(rebuild=0, cellar="any")
        path.write_text(json.dumps(data))
        meta = dict(version="1", bottled=False, unsupported=None,
                    recipe=hashlib.sha256(self.formula.read_bytes()).hexdigest())
        plan = dict(environment="sequoia-x86_64-v1", waves={"0": ["leaf"]}, selected={"leaf": meta})
        head = git(self.core, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "checkout"):
            prepare(batch, self.core, REPO, plan, "wave0", self.base)
        meta["version"] = "2"
        with self.assertRaisesRegex(ValueError, "plan mismatch"):
            prepare(batch, self.core, REPO, plan, "wave0", head)
        (batch / ".staged").rmdir()
        meta["version"] = "1"
        prepare(batch, self.core, REPO, plan, "wave0", head)
        write_blocks(batch, self.core)
        self.assertEqual(self.formula.read_text(), SOURCE)
        with self.assertRaisesRegex(ValueError, "Homebrew merge"):
            merged(SOURCE, data["leaf"]["bottle"])

    def test_old_leaf_is_restored_whole_and_other_updates_ship(self):
        other = self.formula.with_name("other.rb")
        other.write_text("changed\n")
        self.commit("other")
        tree = stable_tree(self.core, self.repo, DAY)
        self.assertEqual(git(self.core, "show", f"{tree}:Formula/l/leaf.rb"), SOURCE.strip())
        self.assertEqual(git(self.core, "show", f"{tree}:Formula/l/other.rb"), "changed")
        self.assertEqual(git(self.core, "rev-parse", "origin/main"), self.base)
        self.assertIn("without a bottle", git(self.core, "show", "HEAD:Formula/l/leaf.rb"))

    def test_shared_dependency_is_not_frozen(self):
        self.formula.with_name("consumer.rb").write_text('  depends_on "leaf"\n')
        self.commit("consumer")
        report = {}
        tree = stable_tree(self.core, self.repo, DAY, report=report)
        self.assertEqual(tree, git(self.core, "rev-parse", "origin/main^{tree}"))
        self.assertEqual(report["mode"], "held")
        self.assertEqual(report["lost"], ["leaf"])
        self.assertIn("without a bottle", self.formula.read_text())

    def test_backfill_requires_identical_recipe_and_unchanged_runtime(self):
        upstream = '  bottle do\n    sha256 arm64_sequoia: "other"\n  end\n'
        other = self.formula.with_name("other.rb")
        other.write_text(upstream)
        self.commit("base without Intel bottle")
        git(self.core, "update-ref", "refs/remotes/origin/main", git(self.core, "rev-parse", "HEAD"))
        other.write_text(SOURCE)
        self.commit("add Intel bottle")
        other_manifest = self.active / "other--1.sequoia.bottle.json"
        data = item()
        data["formula"].update(name="other", tap_git_path="Formula/l/other.rb")
        data["bottle"].update(cellar="any", rebuild=0)
        other_manifest.write_text(json.dumps({"other": data}))
        report = {}
        tree = stable_tree(self.core, self.repo, DAY, report=report, additions_only=True)
        self.assertEqual(report["backfilled"], ["other"])
        self.assertEqual(git(self.core, "diff", "--name-only", "origin/main", tree), "Formula/l/other.rb")
        data["bottle"]["tags"]["sequoia"]["tab"]["runtime_dependencies"] = [{"full_name": "missing"}]
        other_manifest.write_text(json.dumps({"other": data}))
        stable_tree(self.core, self.repo, DAY, report=report, additions_only=True)
        self.assertEqual(report["mode"], "held")
        data["bottle"]["tags"]["sequoia"]["tab"]["runtime_dependencies"] = []
        other_manifest.write_text(json.dumps({"other": data}))
        other.write_text(SOURCE + "revision 2\n")
        self.commit("changed recipe")
        stable_tree(self.core, self.repo, DAY, report=report, additions_only=True)
        self.assertEqual(report["mode"], "held")

    def test_bad_or_outdated_snapshot_blocks_promotion(self):
        (self.repo / "candidate.txt").write_text(self.base)
        with self.assertRaisesRegex(ValueError, "candidate HEAD"):
            stable_tree(self.core, self.repo, DAY)
        self.formula.write_text(SOURCE.replace(SHA, "a" * 64))
        self.commit("wrong digest")
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            stable_tree(self.core, self.repo, DAY)

    def test_refuse_to_change_workflows_or_publish_unaccounted_gaps(self):
        (self.repo / "targets.txt").write_text("")
        with self.assertRaisesRegex(ValueError, "unrecorded"):
            stable_tree(self.core, self.repo, DAY)
        (self.core / ".github").mkdir()
        (self.core / ".github/workflow").write_text("test")
        self.commit("workflow")
        with self.assertRaisesRegex(ValueError, "workflow"):
            stable_tree(self.core, self.repo, DAY)

    def test_hold_safety(self):
        bottle = item()["bottle"]
        self.assertFalse(matches(SOURCE.replace("sequoia:", "arm64_sequoia:"), bottle))
        self.assertFalse(matches(SOURCE.replace(URL, "other"), bottle))
        def allowed(name="leaf", since="2026-12-15", used=None, unchanged=None, candidate="new"):
            return can_hold(name, bottle, SOURCE, candidate, since, POLICY, DAY,
                            used or set(), unchanged or set())
        self.assertTrue(allowed())
        self.assertFalse(allowed(name="curl@8"))
        self.assertFalse(allowed(since="2026-12-04"))
        self.assertFalse(allowed(used={"leaf"}))
        self.assertFalse(allowed(candidate="  disable! date: today"))
        bottle["tags"]["sequoia"]["tab"]["runtime_dependencies"].append({"full_name": "lib"})
        self.assertFalse(allowed())
        self.assertTrue(allowed(unchanged={"lib"}))

    def test_replay_only_reuses_exactly_matching_recipe_and_block(self):
        upstream = '  bottle do\n    sha256 arm64_sequoia: "other"\n  end\n'
        bottle = item()["bottle"] | {"cellar": "any", "rebuild": 0}
        self.assertTrue(reusable(SOURCE, upstream, bottle))
        self.assertTrue(reusable(SOURCE.replace("cellar: :any, ", ""), upstream,
                                 bottle | {"cellar": "/usr/local/Cellar"}))
        self.assertFalse(reusable(SOURCE, upstream + "revision 1\n", bottle))
        self.assertFalse(reusable(SOURCE.replace(SHA, "broken"), upstream, bottle))
        self.assertFalse(reusable(SOURCE, upstream.replace("arm64_sequoia", "all"), bottle))
        self.assertFalse(reusable(SOURCE, upstream.replace("arm64_sequoia", "sequoia"), bottle))
        self.assertFalse(reusable(SOURCE, upstream + upstream, bottle))
        self.assertFalse(reusable(SOURCE, upstream, bottle | {"rebuild": 1}))
        self.assertFalse(reusable(SOURCE, upstream, bottle | {"root_url": "changed"}))
        self.assertEqual(list(previous_sources(self.core, ["missing", "Formula/l/leaf.rb"])),
                         ["", self.formula.read_text()])

    def test_cleanup_guard(self):
        self.formula.write_text(SOURCE)
        verify_fork_references(self.core, REPO, self.active)
        self.formula.write_text(SOURCE.replace(SHA, "b" * 64))
        with self.assertRaisesRegex(SystemExit, "non-current"):
            verify_fork_references(self.core, REPO, self.active)

    def test_recovery_checks_alias_targets_on_both_revisions(self):
        alias = self.core / "Aliases/tool"
        alias.symlink_to("../Formula/a/alpha.rb")
        self.commit("old alias")
        old = git(self.core, "rev-parse", "HEAD")
        alias.unlink()
        alias.symlink_to("../Formula/b/beta.rb")
        self.commit("new alias")
        git(self.core, "remote", "add", "origin", self.core.as_uri())
        self.assertEqual(changed_formulae(self.core, old), {"tool", "alpha", "beta"})
        alias.unlink()
        alias.write_text("could be a regular file")
        self.commit("unexpected alias")
        with self.assertRaisesRegex(ValueError, "cannot verify modified alias"):
            changed_formulae(self.core, old)

    def test_recovery_source_is_restricted(self):
        source = {"head_repository": {"full_name": REPO}, "head_branch": "main",
                  "status": "completed", "path": ".github/workflows/build-bottles.yml",
                  "event": "workflow_run"}
        verify_source(source, REPO)
        for change in [{"head_branch": "feature"}, {"event": "pull_request"}, {"status": "queued"},
                       {"head_repository": {"full_name": "other/repo"}}, {"path": "other.yml"}]:
            with self.assertRaises(ValueError):
                verify_source(source | change, REPO)

    def test_recovery_checks_architecture_remote_and_checksum(self):
        path = self.pair()
        self.assertEqual(read_pair(path, REPO, URL)[:2], ("leaf", "1"))
        for before, after in [("x86_64", "arm64"), ("owner/homebrew-core", "other/core"),
                              ("Formula/l", "../l"), ("releases/download/bottles", "releases/download/bad")]:
            original = path.read_text()
            path.write_text(original.replace(before, after))
            with self.assertRaises(ValueError):
                read_pair(path, REPO, URL)
            path.write_text(original)
        path.with_suffix(".tar.gz").write_bytes(b"different build")
        with self.assertRaisesRegex(ValueError, "checksum"):
            read_pair(path, REPO, URL)

    def test_publish_rolls_on_collision_and_records_the_same_candidate(self):
        # Real shell entry points, local file remotes, and no GitHub or Homebrew writes.
        root = Path(__file__).resolve().parents[1]
        project = self.repo / "project"
        project.mkdir()
        shutil.copytree(root / "scripts", project / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(self.active, project / "manifest")
        remotes = {}
        for repo in (project, self.core):
            if repo == project:
                git(repo, "init", "-q", "-b", "main")
                git(repo, "config", "user.name", "Test")
                git(repo, "config", "user.email", "test@example.invalid")
                git(repo, "add", ".")
                git(repo, "commit", "-qm", "baseline")
            remote = self.repo / (repo.name + ".git")
            git(self.repo, "clone", "--bare", "-q", str(repo), str(remote))
            git(repo, "remote", "add", "origin", remote.as_uri())
            remotes[repo] = remote
        self.pair()
        (self.repo / "batch").rename(project / "bottles")
        brew = self.repo / "brew"
        brew.write_text("""#!/bin/bash
set -eu
case "$1" in
  --repo) echo "$MOCK_CORE";;
  ruby) echo '{"leaf":{"version":"1","bottled":false,"deps":[],"unsupported":null}}';;
  bottle)
    [ "$2 $3 $4" = "--merge --write --no-commit" ]
    grep -q 'download/bottles-2"' "$5"
    echo "$MOCK_SOURCE" > "$MOCK_CORE/Formula/l/leaf.rb";;
  *) exit 1;;
esac
""")
        gh = self.repo / "gh"
        gh.write_text("""#!/bin/bash
set -eu
case "$*" in
  "api --paginate --slurp "*"/releases?per_page=100") echo '[[{"tag_name":"bottles","id":8}]]';;
  "api --paginate --slurp "*"/releases/8/assets?per_page=100")
    echo '[[{"name":"leaf-1.sequoia.bottle.tar.gz"}]]';;
  "release view bottles-2 "*) exit 1;;
  "release create bottles-2 "*) touch "$MOCK_CORE/../created";;
  "release upload bottles-2 ./leaf-1.sequoia.bottle.tar.gz -R owner/intel-bottles")
    test -e "$MOCK_CORE/../created"
    cp "$4" "$MOCK_CORE/../uploaded";;
  *) echo "unexpected gh $*" >&2; exit 1;;
esac
""")
        for script in (brew, gh):
            script.chmod(0o755)
        updated = SOURCE.replace(URL, URL + "-2")
        env = dict(os.environ, PATH=f"{self.repo}:{os.environ['PATH']}", GIT_ALLOW_PROTOCOL="file",
                   MOCK_CORE=str(self.core), MOCK_SOURCE=updated, BOTTLES_REPO=REPO,
                   STAGE="wave0", RELEASE_TAG="bottles", EXPECTED_BOTTLE_TAG="sequoia",
                   BOTTLE_DIR=str(project / "bottles"), RECOVER_RUN="", RETRY_DELAY_SECONDS="0")
        empty = subprocess.run(["./scripts/publish.sh"], cwd=project,
                               env=env | {"BOTTLE_DIR": str(self.repo / "empty")},
                               text=True, capture_output=True)
        self.assertNotEqual(empty.returncode, 0)
        self.assertIn("no verified bottles", empty.stderr)
        self.assertFalse((self.repo / "created").exists())
        for script in ("publish.sh", "record_manifest.sh"):
            result = subprocess.run([f"./scripts/{script}"], cwd=project, env=env,
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.repo / "uploaded").read_bytes(), b"binary")
        self.assertEqual(git(remotes[self.core], "rev-parse", "main"), self.base)
        self.assertEqual(git(remotes[self.core], "show", "intel-candidate:Formula/l/leaf.rb"), updated.strip())
        self.assertEqual(git(remotes[project], "show", "main:candidate.txt"),
                         git(remotes[self.core], "rev-parse", "intel-candidate"))
        manifest = git(remotes[project], "show", "main:manifest/leaf--1.sequoia.bottle.json")
        self.assertEqual(json.loads(manifest)["leaf"]["bottle"]["root_url"], URL + "-2")

    def test_no_downloads_is_empty_only_for_normal_publish(self):
        directory = self.repo / "absent"
        self.assertEqual(stage(directory, self.core, REPO, "bottles"), set())
        self.assertTrue((directory / ".staged").is_dir())
        with self.assertRaisesRegex(ValueError, "no compatible"):
            stage(self.repo / "other", self.core, REPO, "bottles", recovery=True)

    @patch("stage_bottles.brewinfo.bottle_graph")
    def test_pair_deduplication_and_stale_version(self, graph):
        graph.return_value = {"leaf": {"version": "1", "deps": [], "bottled": False, "unsupported": None}}
        self.pair()
        self.pair("other")
        directory = self.repo / "batch"
        self.assertEqual(stage(directory, self.core, REPO, "bottles"), {"leaf"})
        self.assertEqual(len(list((directory / ".staged").iterdir())), 2)
        (directory / ".staged").rename(self.repo / "previous")
        graph.return_value["leaf"]["version"] = "2"
        with self.assertRaisesRegex(ValueError, "stale build"):
            stage(directory, self.core, REPO, "bottles")

    @patch("stage_bottles.changed_formulae", return_value={"dependency"})
    @patch("stage_bottles.brewinfo.bottle_graph")
    def test_recovery_blocks_changed_dependency(self, graph, changed):
        graph.return_value = {"leaf": {"version": "1", "deps": ["dependency"], "bottled": False,
                                        "unsupported": None}, "dependency": {"deps": []}}
        self.pair()
        with self.assertRaisesRegex(ValueError, "no compatible"):
            stage(self.repo / "batch", self.core, REPO, "bottles", recovery=True)
