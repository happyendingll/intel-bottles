"""Deterministic scheduling of missing Intel bottles. No Homebrew or GitHub I/O."""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import date, timedelta

MAX_WAVES = 5
MATRIX_LIMIT = 256


def tier(name: str, policy: dict) -> str:
    family = name.split("@", 1)[0]
    for key in ("manual", "daily", "frequent"):
        if name in policy[key] or family in policy[key]:
            return key
    return "regular"


def due_on(name: str, since: date, policy: dict) -> date:
    """Spread the first attempt over the interval. Overdue work stays eligible."""
    interval = policy.get(tier(name, policy) + "_days", 1)
    slot = int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "big")
    return since + timedelta(days=(slot - since.toordinal()) % interval)


def block_reason(failure: dict, info: dict, environment: str, today: date) -> str:
    if not failure or failure["version"] != info["version"]:
        return ""
    if failure.get("recipe") != info["recipe"] or failure["environment"] != environment:
        return ""
    if failure["kind"] in {"checksum", "platform"}:
        return failure["kind"]
    if date.fromisoformat(failure["retry_on"]) > today:
        return "cooldown"
    return ""


def levels(deps: dict[str, set[str]], limit: int = MAX_WAVES) -> dict[str, int]:
    """Topological levels for roots whose entire dependency chain is known."""
    level = {}
    for wave in range(limit):
        ready = [n for n, children in deps.items() if n not in level and children <= level.keys()]
        if not ready:
            break
        level.update(dict.fromkeys(ready, wave))
    return level


def manual_waves(deps: dict[str, set[str]]) -> dict[int, list[str]]:
    """Explicit jobs may build their own dependencies, even beyond five levels."""
    depth = levels(deps)
    # Use the next contiguous wave for an unresolved cycle. The caller gates
    # each wave on the previous publish, so an empty intermediate wave is fatal.
    last = min(MAX_WAVES - 1, max(depth.values(), default=-1) + 1)
    waves = {}
    for name in sorted(deps):
        waves.setdefault(depth.get(name, last), []).append(name)
    return waves


def schedule(
    roots: list[str],
    deps: dict[str, set[str]],
    info: dict[str, dict],
    policy: dict,
    state: dict,
    failures: dict,
    excluded: set[str],
    today: date,
) -> dict:
    """Compute the plan and reserve the daily budget before dispatch.

    deps contains the transitive build and runtime chain for every missing root,
    including names outside targets.txt. Only unbottled dependencies consume slots.
    """
    if not 1 <= policy["daily_limit"] <= MATRIX_LIMIT:
        raise ValueError("daily_limit must be 1..256")
    for key in ("runner_minutes", "default_minutes", "frequent_days", "regular_days"):
        if not isinstance(policy[key], int) or policy[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    if not policy["cooldown_days"] or min(policy["cooldown_days"]) < 1:
        raise ValueError("expected positive cooldown_days")
    # Exact names only. A family entry must not opt every versioned compiler in.
    floors = policy.get("auto_blocker_minutes", {})
    if not isinstance(floors, dict) or any(
        tier(n, policy) != "manual" or type(cost) is not int or cost < 1
        for n, cost in floors.items()
    ):
        raise ValueError("auto_blocker_minutes requires manual formulae and positive minute estimates")
    pending = state.get("pending", {})
    history = state.get("minutes", {})
    used = state.get("reserved", {})
    if used.get("day") != today.isoformat():
        used = {"day": today.isoformat(), "jobs": 0, "minutes": 0}
    used = dict(used)
    since = {name: date.fromisoformat(pending.get(name, today.isoformat())) for name in roots}
    due = {name: due_on(name, since[name], policy) for name in roots}
    missing = {name for name, meta in info.items() if not meta["bottled"]}
    reasons = {}
    for name in missing:
        meta = info[name]
        if name in excluded:
            reasons[name] = "excluded"
        elif meta.get("unsupported"):
            reasons[name] = meta["unsupported"]
        elif reason := block_reason(failures.get(name, {}), meta, policy["environment"], today):
            reasons[name] = reason
        elif tier(name, policy) == "manual" and name not in floors:
            reasons[name] = "manual"

    graph = {}
    for name in roots:
        if name not in deps:
            reasons[name] = "unresolved"
            continue
        blocked = sorted(deps[name] & reasons.keys())
        if blocked:
            reasons.setdefault(name, f"blocked by {blocked[0]}")
        if name in reasons:
            continue
        graph[name] = (deps[name] & missing) - {name}

    # A due root pulls in its stale dependencies, even outside their own slot.
    # Missing dependencies not in targets are also budgeted, including new ones.
    for name in set().union(*graph.values()) - graph.keys():
        if name not in deps or name in reasons:
            reasons.setdefault(name, "unresolved")
        else:
            graph[name] = (deps[name] & missing) - {name}
    depth = levels(graph, len(graph))
    # Count each due consumer once, including transitive dependencies. A manual
    # root alone cannot generate demand for itself or any other toolchain.
    demand = Counter(dep for root in roots
                     if root in depth and root not in floors and due[root] <= today
                     for dep in graph[root])
    priorities = sorted((n for n, count in demand.items() if count >= 2 or n in floors),
                        key=lambda n: (-demand[n], depth[n], n))
    selected = set()
    charged = 0
    ranks = {"daily": 0, "frequent": 1, "regular": 2, "manual": 3}

    def priority(name):
        # After the shared dependencies, prefer daily updates and overdue work.
        rank = ranks[tier(name, policy)]
        if rank > 0 and (today - due[name]).days >= policy["regular_days"]:
            rank = 1
        return rank, due[name], since[name], name

    def reserve(name):
        nonlocal charged
        # For a long chain, make progress on the prerequisites even when
        # none of them is itself a target. Only ever dispatch a closed subset.
        batch = (graph[name] | {name}) - selected
        for n in sorted(batch, key=lambda n: (depth[n], n)):
            if depth[n] >= MAX_WAVES:
                break
            cost = max(history.get(n, policy["default_minutes"]), floors.get(n, 0))
            if (not graph[n] <= selected
                    or used["jobs"] + len(selected) >= policy["daily_limit"]
                    or used["minutes"] + charged + cost > policy["runner_minutes"]):
                continue
            selected.add(n)
            charged += cost

    for name in priorities:
        reserve(name)
    for name in sorted(roots, key=priority):
        if name in reasons or name in selected:
            continue
        if name not in depth:
            reasons[name] = "depth or cycle"
            continue
        if name in floors and not demand[name]:
            reasons[name] = "manual"
            continue
        if due[name] > today:
            reasons[name] = "not due"
            continue
        reserve(name)
        if name not in selected:
            reasons[name] = "depth or cycle" if depth[name] >= MAX_WAVES else "budget"

    waves = {}
    for n in sorted(selected, key=lambda n: (-demand[n], n)):
        waves.setdefault(depth[n], []).append(n)
        reasons.pop(n, None)
    used["jobs"] += len(selected)
    used["minutes"] += charged
    state.update(pending={n: d.isoformat() for n, d in since.items()}, reserved=used)
    return {
        "waves": waves, "estimated_minutes": charged, "reserved": used,
        "blockers": {n: {"consumers": demand[n], "wave": depth[n]} for n in priorities if n in selected},
        "selected": {n: info[n] for n in sorted(selected)},
        "deferred": {n: reasons[n] for n in roots if n not in selected},
        "environment": policy["environment"],
    }
