"""Reuse identical, verified bottle blocks; delegate changed Formulae to Homebrew."""

import io
import json
import re
import subprocess
import sys
from pathlib import Path

BLOCK = re.compile(r"^  bottle do\n(?:    [^\n]+\n)+  end\n", re.M)


def simple_block(bottle: dict) -> str | None:
    """Accept only the simple one-tag DSL that this project actually publishes."""
    if bottle.get("rebuild") != 0 or set(bottle["tags"]) != {"sequoia"}:
        return None
    tag = bottle["tags"]["sequoia"]
    cellar = tag.get("cellar", bottle.get("cellar"))
    if cellar not in {"any", "any_skip_relocation", "/usr/local/Cellar"}:
        return None
    attribute = "" if cellar == "/usr/local/Cellar" else f"cellar: :{cellar}, "
    return ('  bottle do\n'
            f'    root_url "{bottle["root_url"]}"\n'
            f'    sha256 {attribute}sequoia: "{tag["sha256"]}"\n'
            '  end\n')


def reusable(previous: str, upstream: str, bottle: dict) -> bool:
    expected = simple_block(bottle)
    if not expected or previous.count(expected) != 1 or previous.count("  bottle do\n") != 1:
        return False
    match = BLOCK.search(upstream)
    if not match or upstream.count("  bottle do\n") != 1:
        return False
    if re.search(r"\b(?:all|sequoia):", match[0]):
        return False
    return previous == upstream[:match.start()] + expected + upstream[match.end():]


def previous_sources(core: Path, paths: list[str]):
    """One git process per batch instead of one git process per Formula."""
    requests = "".join(f"HEAD:{p}\n" for p in paths).encode()
    data = subprocess.check_output(["git", "-C", str(core), "cat-file", "--batch"], input=requests)
    stream = io.BytesIO(data)
    for _ in paths:
        header = stream.readline().split()
        if header[-1] == b"missing":
            yield ""
            continue
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError("unexpected git cat-file response")
        source = stream.read(int(header[2])).decode()
        if stream.read(1) != b"\n":
            raise ValueError("truncated git cat-file response")
        yield source


def replay(core: Path, manifests: list[Path]) -> None:
    pending = []
    for offset in range(0, len(manifests), 200):
        batch = manifests[offset:offset + 200]
        entries = []
        for path in batch:
            payload, = json.loads(path.read_text()).values()
            rel = payload["formula"]["tap_git_path"]
            if not re.fullmatch(r"Formula/[a-z0-9]+/[a-z0-9@+_.-]+\.rb", rel):
                raise ValueError(f"invalid Formula path: {rel}")
            entries.append((rel, payload["bottle"]))
        previous = previous_sources(core, [rel for rel, _ in entries])
        for path, (rel, bottle), old in zip(batch, entries, previous, strict=True):
            target = core / rel
            if target.is_symlink():
                raise ValueError(f"unexpected Formula symlink: {rel}")
            if reusable(old, target.read_text(), bottle):
                target.write_text(old)
            else:
                pending.append(path)
    print(f"Reused {len(manifests) - len(pending)} blocks; Homebrew will merge {len(pending)}")
    for offset in range(0, len(pending), 200):
        subprocess.run(["brew", "bottle", "--merge", "--write", "--no-commit",
                        *pending[offset:offset + 200]], check=True)


if __name__ == "__main__":
    replay(Path(sys.argv[1]), [Path(line.rstrip("\n").split("\t")[1])
                              for line in sys.stdin if line.startswith("APPLY\t")])
