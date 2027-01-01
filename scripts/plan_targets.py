#!/usr/bin/env python3
"""Plan a bounded refresh on the candidate tap. Explicit manual roots bypass cadence."""

import argparse
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import brewinfo
import budget_catchup
from refresh_policy import MATRIX_LIMIT, MAX_WAVES, manual_waves, schedule

REPO = Path(__file__).resolve().parent.parent
POLICY = REPO / "refresh-policy.json"
STATE = REPO / "refresh-state.json"
FAILURES = REPO / "build-failures.json"


def save(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n")


def validate_names(names: list[str]) -> None:
    for name in names:
        if not re.fullmatch(r"[a-z0-9][a-z0-9@+_.-]*", name):
            raise ValueError(f"expected a short homebrew-core Formula name, got {name!r}")


def read_list(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]


def runner_for(name: str, timeout_cap: int | None = None) -> dict:
    """Matrix entry for a formula: which runner builds it, and its timeout."""
    config = json.loads((REPO / "runners.json").read_text())
    profile_name = config.get("assign", {}).get(name, "default")
    profile = config["profiles"][profile_name]
    timeout = profile["timeout"]
    if timeout_cap is not None:
        timeout = min(timeout, timeout_cap)
    return {
        "formula": name,
        "labels": profile["labels"],
        "timeout": timeout,
        "profile": profile_name,
    }


def make_plan(targets: list[str], override: list[str], policy: dict, state: dict,
              failures: dict, excluded: set[str], today) -> dict:
    names = list(dict.fromkeys(override or targets))
    validate_names(names)
    if override and len(names) > MATRIX_LIMIT:
        raise ValueError("split manual requests into batches of at most 256 roots")
    graph = brewinfo.bottle_graph(names)
    missing = [name for name in names if not graph[name]["bottled"]]
    deps = {
        n: set(brewinfo.dependency_closure(graph, n))
        for n, meta in graph.items() if not meta["bottled"]
    }
    info = {n: {k: v for k, v in meta.items() if k != "deps"} for n, meta in graph.items()}
    if override:
        unknown = [n for n in names if info[n]["unsupported"] == "unresolved"]
        if unknown:
            raise ValueError(f"unknown manual roots: {unknown}")
        waves = manual_waves({n: deps[n].intersection(missing) for n in missing})
        return {"waves": waves, "selected": {n: info[n] for n in missing}, "deferred": {},
                "manual": True, "environment": policy["environment"]}

    # Changing a Formula, build environment or published version invalidates
    # the old failure. An expired cooldown keeps its streak until a real success.
    for name in list(failures):
        if name not in info:
            continue
        meta = info[name]
        failure = failures[name]
        if (meta["bottled"] or failure["version"] != meta["version"]
                or failure["recipe"] != meta["recipe"]
                or failure["environment"] != policy["environment"]):
            del failures[name]
    plan = schedule(missing, deps, info, policy, state, failures, excluded, today)
    plan["manual"] = False
    return plan


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reserve", action="store_true", help="persist UTC budget reservations")
    args = parser.parse_args()
    policy = json.loads(POLICY.read_text())
    state = json.loads(STATE.read_text())
    failures = json.loads(FAILURES.read_text())
    event = os.environ.get("GITHUB_EVENT_NAME")
    today = datetime.now(timezone.utc).date()
    override = os.environ.get("OVERRIDE", "").split()
    candidate = (REPO / "candidate.txt").read_text().strip() if args.reserve and not override else ""
    if args.reserve and event == "schedule":
        # A job rerun can reuse the earlier Ubuntu check after main has moved.
        eligible, reason = budget_catchup.check(state, candidate, today)
        if override or not eligible:
            raise SystemExit(f"Refusing stale or explicit catch-up: {reason}")
    plan = make_plan(read_list(REPO / "targets.txt"), override, policy, state, failures,
                     set(read_list(REPO / "exclude.txt")), today)
    if args.output:
        save(args.output, plan)
    if args.reserve and not plan["manual"]:
        budget_catchup.record(state, plan, event, candidate)
        save(STATE, state)
        save(FAILURES, failures)
    if not plan["manual"]:
        counts = Counter(reason.split(" by ")[0] for reason in plan["deferred"].values())
        summary = (f"Deferred {len(plan['deferred'])}: {dict(sorted(counts.items()))}. "
                   f"UTC reservations: {plan['reserved']['jobs']}/{policy['daily_limit']} jobs, "
                   f"{plan['reserved']['minutes']}/{policy['runner_minutes']} runner-min.\n")
        if args.reserve and state.get("budget_catchup"):
            summary += "本轮预算不足，未安排构建。跨过 UTC 预算日后，北京时间 08:30 检查补跑。\n"
        if plan["blockers"]:
            summary += "\nPriority dependencies (due consumers, counts overlap)\n\n"
            for name, item in plan["blockers"].items():
                summary += (f"- wave{item['wave']} · `{name}` {plan['selected'][name]['version']}"
                            f" · {item['consumers']} consumers\n")
        print(summary)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
                stream.write(summary + "\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            stream.write(f"strict_wave={json.dumps(not plan['manual'])}\n")
    emit(plan["waves"], list(plan["selected"]))


def emit(
    waves: dict[int, list[str]],
    missing: list[str],
    timeout_cap: int | None = None,
) -> None:
    validate_names(missing)
    if sum(map(len, waves.values())) != len(missing) or any(
        i not in range(MAX_WAVES) or len(batch) > MATRIX_LIMIT for i, batch in waves.items()
    ):
        raise ValueError("invalid wave size or unassigned job")
    lines = [f"{len(missing)} formulae need a bottle, in {len(waves)} wave(s)"]
    for index in range(MAX_WAVES):
        names = waves.get(index, [])
        if names:
            shown = ", ".join(names[:8]) + (" …" if len(names) > 8 else "")
            lines.append(f"  wave {index} ({len(names):2d}): {shown}")
    summary = "\n".join(lines) + "\n"
    print(summary)

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a") as fh:
            for index in range(MAX_WAVES):
                entries = [
                    runner_for(n, timeout_cap) for n in waves.get(index, [])
                ]
                fh.write(f"wave{index}={json.dumps(entries)}\n")
            fh.write(f"missing_count={len(missing)}\n")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as fh:
            fh.write(f"## Bottle plan\n\n```\n{summary}```\n")


if __name__ == "__main__":
    main()
