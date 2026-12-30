"""Compare verified Intel coverage and safely backfill a lagging stable branch."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from refresh_policy import tier
from replay_bottles import reusable


def covered(core, ref, prefix):
    result = subprocess.run(
        ["git", "-C", str(core), "grep", "-l", "-F", "-e", f'root_url "{prefix}', ref, "--", "Formula"],
        text=True, stdout=subprocess.PIPE,
    )
    if result.returncode != 1:  # git grep uses 1 for no matches
        result.check_returncode()
    return {Path(line.split(":", 1)[1]).stem for line in result.stdout.splitlines()}


def backfill(core, paths):
    """Base the result on stable. Never copy other candidate changes into it."""
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"))

        def git(*args):
            return subprocess.check_output(["git", "-C", str(core), *args], env=env, text=True).strip()

        git("read-tree", "origin/main")
        if paths:
            git("restore", "--source=HEAD", "--staged", "--", *paths)
        return git("write-tree")


def guard(core, tree, policy, verified, unchanged, previous, prefix, additions_only=False):
    before = covered(core, "origin/main", prefix)
    after = covered(core, tree, prefix)
    if after != verified.keys():
        raise ValueError("proposed bottle coverage differs from the verified manifest set")
    lost = sorted(before - after)
    critical = [n for n in lost if tier(n, policy) != "regular" or n in policy.get("protected", [])]
    report = dict(before=len(before), proposed=len(after), lost=lost, critical=critical,
                  added=sorted(after - before), mode="full")
    if additions_only or critical or len(after) < len(before):
        # Only a byte-for-byte identical stable recipe outside its bottle block
        # may gain a bottle. Require identical runtime dependencies, too.
        safe = []
        for name in report["added"]:
            rel, bottle = verified[name]
            deps = bottle["tags"]["sequoia"].get("tab", {}).get("runtime_dependencies")
            if rel not in previous or not isinstance(deps, list):
                continue
            if any(d["full_name"].split("/")[-1] not in unchanged for d in deps):
                continue
            old = subprocess.check_output(["git", "-C", str(core), "show", f"origin/main:{rel}"], text=True)
            if reusable((core / rel).read_text(), old, bottle):
                safe.append(rel)
        tree = backfill(core, safe)
        names = sorted(Path(path).stem for path in safe)
        if covered(core, tree, prefix) != before.union(names):
            raise ValueError("backfill would change existing bottle coverage")
        report.update(mode="backfill" if names else "held", backfilled=names)
    return tree, report
