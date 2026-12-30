#!/usr/bin/env python3
"""Publish the verified candidate tree as an ordinary child of stable main.

Keep a previous Formula and bottle together only for unaffected leaves. Never
merge old checksums into changed Formulae or hold back shared dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

from coverage_guard import guard
from plan_targets import POLICY, REPO, STATE, read_list
from refresh_policy import tier


def git(core, *args):
    return subprocess.check_output(["git", "-C", str(core), *args], text=True).strip()


def matches(source, bottle):
    sha = bottle["tags"]["sequoia"]["sha256"]
    return (f'"{bottle["root_url"]}"' in source and
            re.search(r'\bsequoia:\s*"' + re.escape(sha) + '"', source) is not None)


def consumers(core):
    """Conservatively include build, test and optional consumers as well."""
    used = set()
    for path in (core / "Formula").rglob("*.rb"):
        used.update(re.findall(r"""(?:depends_on|uses_from_macos)\s+["'](?:homebrew/core/)?([^"']+)""",
                               path.read_text()))
    for alias in (core / "Aliases").iterdir():
        if alias.is_symlink():
            used.add(alias.resolve().stem)
    return used


def can_hold(name, bottle, old, candidate, pending, policy, today, used, unchanged):
    if not pending or tier(name, policy) == "daily" or name in used:
        return False
    if (today - date.fromisoformat(pending)).days >= policy["max_hold_days"]:
        return False
    if not matches(old, bottle) or re.search(r"^\s*(disable!|deprecate!|depends_on :linux)", candidate, re.M):
        return False
    tab = bottle["tags"]["sequoia"].get("tab", {})
    deps = tab.get("runtime_dependencies")
    if not isinstance(deps, list):
        return False
    return all(dep["full_name"].split("/")[-1] in unchanged for dep in deps)


def stable_tree(core, repo, today, *, report=None, additions_only=False):
    expected = (repo / "candidate.txt").read_text().strip()
    if not expected or git(core, "rev-parse", "HEAD") != expected:
        raise ValueError("candidate HEAD differs from the recorded manifest snapshot")
    if git(core, "status", "--porcelain"):
        raise ValueError("expected a clean candidate checkout")
    if git(core, "diff", "--name-only", "origin/main", "HEAD", "--", ".github"):
        raise ValueError("refusing to promote workflow changes in homebrew-core")

    policy = json.loads((repo / POLICY.name).read_text())
    pending = json.loads((repo / STATE.name).read_text()).get("pending", {})
    targets = set(read_list(repo / "targets.txt"))
    changed = set(git(core, "diff", "--no-renames", "--name-only",
                      "origin/main", "HEAD", "--", "Formula").splitlines())
    unchanged = {p.stem for p in (core / "Formula").rglob("*.rb")
                 if p.relative_to(core).as_posix() not in changed}
    previous = set(git(core, "ls-tree", "-r", "--name-only", "origin/main", "Formula").splitlines())
    used = consumers(core)
    verified = {}
    prefixes = set()
    held = []
    unavailable = []
    active = list((repo / "manifest").glob("*.bottle.json"))
    if not active:
        raise ValueError("empty manifest snapshot")
    for path in active:
        payload, = json.loads(path.read_text()).values()
        formula, bottle = payload["formula"], payload["bottle"]
        prefixes.add(bottle["root_url"].split("/releases/download/")[0] + "/releases/download/")
        name, rel = formula["name"], formula["tap_git_path"]
        if not rel.startswith("Formula/") or ".." in Path(rel).parts or Path(rel).stem != name:
            raise ValueError(f"invalid Formula path for {name}")
        candidate = (core / rel).read_text()
        if matches(candidate, bottle):
            verified[name] = (rel, bottle)
            continue
        if name not in targets or bottle["root_url"].split("/releases/")[0] + "/releases/" in candidate:
            raise ValueError(f"unrecorded or inconsistent bottle block for {name}")
        if rel in previous and name in pending and can_hold(
            name, bottle, git(core, "show", f"origin/main:{rel}"), candidate,
            pending[name], policy, today, used, unchanged,
        ):
            held.append(rel)
            verified[name] = (rel, bottle)
        else:
            unavailable.append(name)
    if held:
        git(core, "restore", "--source=origin/main", "--staged", "--worktree", "--", *held)
    tree = git(core, "write-tree")
    print(f"Stable snapshot: {len(active)} manifests, {len(held)} previous leaves retained, "
          f"{len(unavailable)} without a matching local bottle")
    print("Retained:", ", ".join(sorted(Path(p).stem for p in held)) or "none")
    print("Unavailable:", ", ".join(sorted(unavailable)) or "none")
    if len(prefixes) != 1:
        raise ValueError("expected a single bottle repository")
    prefix, = prefixes
    tree, coverage = guard(core, tree, policy, verified, unchanged, previous, prefix, additions_only)
    if report is not None:
        report.update(coverage)
    return tree


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("core", type=Path)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--additions-only", action="store_true")
    args = parser.parse_args()
    core = args.core
    today = datetime.now(timezone.utc).date()
    report = {"candidate": git(core, "rev-parse", "HEAD"),
              "previous": git(core, "rev-parse", "origin/main"),
              "previous_time": git(core, "log", "-1", "--format=%cI", "origin/main")}
    tree = stable_tree(core, REPO, today, report=report, additions_only=args.additions_only)
    mode = report["mode"]
    print(f"Coverage {report['before']} -> {report['proposed']} before guard. Mode: {mode}")
    print("Lost in full snapshot:", ", ".join(report["lost"]) or "none")
    print("Protected:", ", ".join(report["critical"]) or "none")
    print("Safe additions:", ", ".join(report.get("backfilled", [])) or "none")
    report["result"] = "preview"
    if tree == git(core, "rev-parse", "origin/main^{tree}"):
        report["result"] = "held" if mode == "held" else "unchanged"
        print(f"Stable main {report['result']}")
    elif args.publish:
        # The candidate is not merged into stable history. A concurrent external
        # push must reject this fast-forward rather than overwrite user changes.
        commit = git(core, "commit-tree", tree, "-p", "origin/main", "-m",
                     f"Verified Intel bottles ({today})")
        git(core, "push", "origin", f"{commit}:refs/heads/main")
        report.update(result=mode, commit=commit)
        print(f"Promoted {commit}")
    if os.getenv("RUNNER_TEMP"):
        (Path(os.environ["RUNNER_TEMP"]) / "coverage.json").write_text(json.dumps(report, indent=2))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            print(f"### Stable — {report['result']} ({mode})", file=stream)
            print(f"Previous main {report['previous']} ({report['previous_time']}) · candidate {report['candidate']}", file=stream)
            print(f"Full proposal {report['before']} → {report['proposed']} · protected losses {len(report['critical'])}", file=stream)
            for label in ("critical", "lost", "added", "backfilled"):
                print(f"- {label} ({len(report.get(label, []))}) — " + ", ".join(report.get(label, [])), file=stream)
            print("Stable commit " + report.get("commit", report["previous"]), file=stream)


if __name__ == "__main__":
    main()
