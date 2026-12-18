"""Select a small, explicitly requested batch of optional Formulae."""

import json
import hashlib
import os
import sys
from datetime import datetime, timezone

import brewinfo
from plan_targets import POLICY, REPO, emit, read_list, validate_names
from refresh_policy import manual_waves, tier

WARM_TIMEOUT_MINUTES = 60


def unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def main() -> None:
    try:
        limit = int(os.environ.get("WARM_LIMIT", "10"))
    except ValueError:
        sys.exit("WARM_LIMIT must be an integer")
    if not 1 <= limit <= 100:
        sys.exit("WARM_LIMIT must be between 1 and 100")

    override = os.environ.get("OVERRIDE", "").split()
    catalog = unique(override or read_list(REPO / "catalog.txt"))
    targets = set(read_list(REPO / "targets.txt"))
    excluded = set(read_list(REPO / "exclude.txt"))
    if not override:
        excluded.update(read_list(REPO / "prewarm-failures.txt"))
    candidates = [name for name in catalog if name not in targets and name not in excluded]

    validate_names(candidates)
    graph = brewinfo.bottle_graph(candidates)
    needs = [n for n in candidates if not graph[n]["bottled"]]
    policy = json.loads(POLICY.read_text())
    unavailable = {
        n for n, meta in graph.items()
        if not meta["bottled"] and (meta["unsupported"] or n in targets or n in excluded
                                    or tier(n, policy) == "manual")
    }
    all_deps = {name: set(brewinfo.dependency_closure(graph, name)) for name in needs}
    blocked = {name for name in needs if name in unavailable or all_deps[name] & unavailable}
    if blocked:
        print(
            "note: unavailable optional roots: " + ", ".join(sorted(blocked)),
            file=sys.stderr,
        )
    buildable = [name for name in needs if name not in blocked]

    if override:
        ranked = buildable
        seed = "manual override"
    else:
        seed = os.environ.get("WARM_SEED") or datetime.now(timezone.utc).date().isoformat()
        ranked = sorted(
            buildable,
            key=lambda name: hashlib.sha256(f"{seed}\0{name}".encode()).digest(),
        )
    selected = ranked[:limit]
    print(f"prewarm selection ({seed}, limit {limit}): {', '.join(selected) or 'none'}")

    # Preserve dependency ordering when two selected roots depend on one another. Any
    # unselected dependency is built inside its root job and is published with that root.
    selected_set = set(selected)
    selected_deps = {
        name: all_deps.get(name, set()) & selected_set for name in selected
    }
    emit(manual_waves(selected_deps), selected, timeout_cap=WARM_TIMEOUT_MINUTES)


if __name__ == "__main__":
    main()
