"""Validate downloaded pairs before any Release or fork mutation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote

import brewinfo
from plan_targets import validate_names


def verify_source(run, repo):
    if (run.get("path") != ".github/workflows/build-bottles.yml"
            or run.get("event") not in {"workflow_run", "workflow_dispatch", "schedule"}
            or run.get("status") != "completed" or run.get("head_branch") != "main"
            or (run.get("head_repository") or {}).get("full_name") != repo):
        raise ValueError("recovery requires a completed build-bottles run from this repository's main")


def read_pair(path, repo, root_url):
    (name, item), = json.loads(path.read_text()).items()
    validate_names([name])
    formula, bottle = item["formula"], item["bottle"]
    rel, version = formula["tap_git_path"], formula["pkg_version"]
    revision = formula["tap_git_revision"]
    if (formula["name"] != name or not re.fullmatch(r"Formula/[a-z0-9]+/" + re.escape(name) + r"\.rb", rel)
            or formula["path"] != "Library/Taps/homebrew/homebrew-core/" + rel
            or formula["tap_git_remote"].removesuffix(".git") != f"https://github.com/{repo.split('/')[0]}/homebrew-core"
            or not re.fullmatch(r"[0-9a-f]{40}", revision)
            or path.name != f"{name}--{version}.sequoia.bottle.json"):
        raise ValueError(f"invalid Formula identity: {path}")
    if bottle["root_url"] != root_url or set(bottle["tags"]) != {"sequoia"}:
        raise ValueError(f"unexpected tag or release URL: {path}")
    tag = bottle["tags"]["sequoia"]
    tar = path.with_suffix(".tar.gz")
    if (tag["local_filename"] != tar.name or unquote(tag["filename"]) != tar.name.replace("--", "-", 1)
            or tag["tab"]["arch"] != "x86_64" or tar.is_symlink() or path.is_symlink()):
        raise ValueError(f"unexpected tarball identity: {tar}")
    digest = hashlib.sha256()
    with tar.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != tag["sha256"]:
        raise ValueError(f"checksum mismatch: {tar}")
    return name, version, revision, tar


def changed_formulae(core, revision):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(core), *args], text=True).strip()

    if revision == git("rev-parse", "HEAD"):
        return set()
    git("fetch", "--quiet", "--depth=1", "--no-tags", "origin", revision)
    paths = git("diff", "--no-renames", "--name-only", revision, "HEAD").splitlines()
    if any(p.startswith(("Patches/", "Abstract/")) for p in paths):
        raise ValueError("shared patches or abstract Formulae changed; rebuild instead")
    changed = {Path(p).stem for p in paths if p.startswith("Formula/")}
    # An unrelated alias change must not invalidate the entire artifact set.
    # Protect the alias and both its previous and current resolved formulae.
    for path in paths:
        if not path.startswith("Aliases/"):
            continue
        changed.add(Path(path).name)
        for ref in (revision, "HEAD"):
            entry = git("ls-tree", ref, "--", path)
            if not entry:
                continue
            link = git("show", f"{ref}:{path}")
            if not entry.startswith("120000 blob ") or not re.fullmatch(
                r"\.\./Formula/[a-z0-9]+/[a-z0-9@+_.-]+\.rb", link
            ):
                raise ValueError(f"cannot verify modified alias {path}")
            changed.add(Path(link).stem)
    return changed


def stage(directory, core, repo, base, recovery=False):
    paths = sorted(directory.glob("*.bottle.json")) + sorted(directory.glob("*/*.bottle.json"))
    staged = directory / ".staged"
    staged.mkdir(parents=True)
    root_url = f"https://github.com/{repo}/releases/download/{base}"
    pairs = [(path, *read_pair(path, repo, root_url)) for path in paths]
    graph = brewinfo.bottle_graph(sorted({pair[1] for pair in pairs}))
    revisions = {}
    kept = set()
    head = subprocess.check_output(["git", "-C", str(core), "rev-parse", "HEAD"], text=True).strip()
    for path, name, version, revision, tar in pairs:
        if name in kept:
            print(f"Duplicate verified pair for {name}, keeping the first")
            continue
        meta = graph[name]
        if recovery:
            if meta["version"] != version or meta["bottled"] or meta["unsupported"]:
                print(f"Skipping outdated, already bottled or unsupported {name}")
                continue
            if revision not in revisions:
                revisions[revision] = changed_formulae(core, revision)
            if revisions[revision].intersection([name, *brewinfo.dependency_closure(graph, name)]):
                print(f"Skipping changed recipe or dependency for {name}")
                continue
        elif revision != head or meta["version"] != version:
            raise ValueError(f"stale build snapshot for {name}")
        shutil.copy2(path, staged / path.name)
        # The verified downloads and their staging area share a filesystem.
        # A hard link keeps a large recovery from doubling its disk usage.
        os.link(tar, staged / tar.name)
        kept.add(name)
    print(f"Verified {len(pairs)} pairs, staged {len(kept)} bottles")
    if recovery and not kept:
        raise ValueError("no compatible unexpired bottles to recover")
    return kept


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-run", type=Path)
    args = parser.parse_args()
    if args.check_run:
        verify_source(json.loads(args.check_run.read_text()), os.environ["GITHUB_REPOSITORY"])
        return
    core = Path(subprocess.check_output(["brew", "--repo", "homebrew/core"], text=True).strip())
    stage(Path(os.environ["BOTTLE_DIR"]), core, os.environ["BOTTLES_REPO"],
          os.environ["RELEASE_TAG"], bool(os.environ.get("RECOVER_RUN")))


if __name__ == "__main__":
    main()
