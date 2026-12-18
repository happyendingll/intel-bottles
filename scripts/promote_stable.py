#!/usr/bin/env python3
"""Publish the verified candidate tree as an ordinary child of stable main.

Keep a previous Formula and bottle together only for unaffected leaves. Never
merge old checksums into changed Formulae or hold back shared dependencies.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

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


def stable_tree(core, repo, today):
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
    held = []
    unavailable = []
    active = list((repo / "manifest").glob("*.bottle.json"))
    if not active:
        raise ValueError("empty manifest snapshot")
    for path in active:
        payload, = json.loads(path.read_text()).values()
        formula, bottle = payload["formula"], payload["bottle"]
        name, rel = formula["name"], formula["tap_git_path"]
        if not rel.startswith("Formula/") or ".." in Path(rel).parts or Path(rel).stem != name:
            raise ValueError(f"invalid Formula path for {name}")
        candidate = (core / rel).read_text()
        if matches(candidate, bottle):
            continue
        if name not in targets or bottle["root_url"].split("/releases/")[0] + "/releases/" in candidate:
            raise ValueError(f"unrecorded or inconsistent bottle block for {name}")
        if rel in previous and name in pending and can_hold(
            name, bottle, git(core, "show", f"origin/main:{rel}"), candidate,
            pending[name], policy, today, used, unchanged,
        ):
            held.append(rel)
        else:
            unavailable.append(name)
    if held:
        git(core, "restore", "--source=origin/main", "--staged", "--worktree", "--", *held)
    tree = git(core, "write-tree")
    print(f"Stable snapshot: {len(active)} manifests, {len(held)} previous leaves retained, "
          f"{len(unavailable)} without a matching local bottle")
    print("Retained:", ", ".join(sorted(Path(p).stem for p in held)) or "none")
    print("Unavailable:", ", ".join(sorted(unavailable)) or "none")
    return tree


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("core", type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    core = args.core
    today = datetime.now(timezone.utc).date()
    tree = stable_tree(core, REPO, today)
    if tree == git(core, "rev-parse", "origin/main^{tree}"):
        print("Stable main already matches")
    elif args.publish:
        # The candidate is not merged into stable history. A concurrent external
        # push must reject this fast-forward rather than overwrite user changes.
        commit = git(core, "commit-tree", tree, "-p", "origin/main", "-m",
                     f"Verified Intel bottles ({today})")
        git(core, "push", "origin", f"{commit}:refs/heads/main")
        print(f"Promoted {commit}")


if __name__ == "__main__":
    main()
