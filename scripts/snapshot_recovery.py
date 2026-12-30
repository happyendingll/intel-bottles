"""Recover an unchanged Intel build snapshot without evaluating Formulae on Linux."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from replay_bottles import BLOCK, reusable, simple_block
from stage_bottles import read_pair


def merged(source, bottle):
    match = BLOCK.search(source)
    block = simple_block(bottle)
    if not match or not block:
        raise ValueError("unsupported bottle block or cellar")
    result = source[:match.start()] + block + source[match.end():]
    if not reusable(result, source, bottle):
        raise ValueError("requires Homebrew merge")
    return result


def prepare(directory, core, repo, plan, wave, expected):
    core = core.resolve()
    # Exact git identity covers dependencies, aliases, patches and shared files.
    head = subprocess.check_output(["git", "-C", core, "rev-parse", "HEAD"], text=True).strip()
    if head != expected or subprocess.check_output(["git", "-C", core, "status", "--porcelain"]):
        raise ValueError("candidate checkout differs from the manifest snapshot")
    if plan["environment"] != "sequoia-x86_64-v1" or not re.fullmatch("wave[0-4]", wave):
        raise ValueError("unsupported environment or wave")
    staged = directory / ".staged"
    staged.mkdir()
    entries = {}
    for path in sorted(directory.glob("*/*.bottle.json")):
        name, version, revision, tar = read_pair(path, repo, f"https://github.com/{repo}/releases/download/bottles")
        item = json.loads(path.read_text())[name]
        target = core / item["formula"]["tap_git_path"]
        if (revision != head or path.parent.name != f"bottles-{wave}-{name}" or name in entries
                or name not in plan["waves"][wave[-1]] or target.is_symlink() or core not in target.resolve().parents):
            raise ValueError(f"unexpected or stale snapshot for {name}")
        meta = plan["selected"][name]
        if (meta["version"] != version or meta["bottled"] is not False or meta["unsupported"] is not None
                or meta["recipe"] != hashlib.sha256(target.read_bytes()).hexdigest()):
            raise ValueError(f"plan mismatch for {name}")
        merged(target.read_text(), item["bottle"])
        entries[name] = (path, tar)
    if not entries or len(entries) != len(list(directory.glob("bottles-*"))):
        raise ValueError("empty or incomplete snapshot")
    for path, tar in entries.values():
        shutil.copy2(path, staged / path.name)
        os.link(tar, staged / tar.name)
    print(f"Verified {len(entries)} snapshot pairs at {head}")


def write_blocks(directory, core):
    for path in sorted((directory / ".staged").glob("*.bottle.json")):
        item, = json.loads(path.read_text()).values()
        target = core / item["formula"]["tap_git_path"]
        target.write_text(merged(target.read_text(), item["bottle"]))


if __name__ == "__main__":
    directory = Path(os.environ["BOTTLE_DIR"]).resolve()
    core = Path(os.environ["SNAPSHOT_CORE"]).resolve()
    if sys.argv[1:] == ["prepare"]:
        prepare(directory, core, os.environ["BOTTLES_REPO"], json.loads(Path(os.environ["SNAPSHOT_PLAN"]).read_text()),
                os.environ["STAGE"], Path("candidate.txt").read_text().strip())
    elif sys.argv[1:] == ["merge"]:
        write_blocks(directory, core)
    else:
        raise SystemExit("expected prepare or merge")
