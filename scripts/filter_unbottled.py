#!/usr/bin/env python3
"""Print, in the order given, the formulae that still need a bottle on this platform.

Order matters: callers pass a topologically sorted chain and build in the order printed.
Formulae upstream has retired are reported and dropped -- they cannot be built anyway.
"""

import os
import sys

import brewinfo


def todo(root: str, graph: dict[str, dict], strict: bool) -> list[str]:
    if graph[root]["bottled"]:
        return []
    if graph[root].get("unsupported"):
        raise SystemExit(f"unsupported platform: {graph[root]['unsupported']} ({root})")
    deps = [n for n in brewinfo.dependency_closure(graph, root) if not graph[n]["bottled"]]
    if strict and deps:
        raise SystemExit("waiting for unbottled dependencies: " + ", ".join(deps))
    return deps + [root]


def main() -> None:
    names = [arg for arg in sys.argv[1:] if arg]
    if len(names) == 2 and names[0] == "--root":
        root = names[1]
        for name in todo(root, brewinfo.bottle_graph([root]), os.getenv("STRICT_WAVE") == "true"):
            print(name)
        return
    if not names:
        return

    needs, _bottled, missing = brewinfo.classify(names)
    if missing:
        print(f"note: skipping, not in homebrew-core: {', '.join(missing)}", file=sys.stderr)

    needed = set(needs)
    seen = set()
    for name in names:
        short = name.split("/")[-1]
        if short in needed and short not in seen:
            seen.add(short)
            print(short)


if __name__ == "__main__":
    main()
