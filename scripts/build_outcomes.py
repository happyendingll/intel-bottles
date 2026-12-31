"""Classify failures at the runner and reconcile a plan once, after publication."""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pipeline_context import manifest_versions
from plan_targets import FAILURES, POLICY, REPO, STATE, save

PENALTIES = {"build", "toolchain", "timeout", "checksum", "platform"}
TRANSIENT = {"network", "infrastructure", "dependency"}


def jobs_from(payload: Any) -> list[dict[str, Any]]:
    """Accept one jobs API response or gh api --paginate --slurp output."""
    pages = payload if isinstance(payload, list) else [payload]
    jobs = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("jobs"), list):
            raise ValueError("incomplete GitHub Actions jobs response")
        jobs.extend(page["jobs"])
    return jobs


def elapsed_seconds(job: dict[str, Any]) -> float:
    """Return wall-clock job duration, or zero for incomplete/invalid timestamps."""
    try:
        started = datetime.fromisoformat(str(job["started_at"]).replace("Z", "+00:00"))
        completed = datetime.fromisoformat(
            str(job["completed_at"]).replace("Z", "+00:00")
        )
    except (KeyError, TypeError, ValueError):
        return 0
    return max(0, (completed - started).total_seconds())


def read_diagnostics(directory: Path) -> dict[str, str]:
    return {path.stem: json.loads(path.read_text())["kind"] for path in directory.glob("*.json")}


def classify(log: str, root: str | None = None) -> str:
    """Only a failed Build and bottle step can create a formula penalty."""
    active = re.findall(r"^bottle build started: (\S+)", log, re.M)
    mismatch = re.search(r"(?:Formula|Bottle) (\S+) \([^)]+\) reports different checksum", log, re.I)
    if root and ((active and active[-1] != root) or (mismatch and mismatch[1] != root)):
        return "dependency"
    if "waiting for unbottled dependencies:" in log:
        return "dependency"
    if re.search(r"reports different checksum|SHA-?256 mismatch|checksum mismatch", log, re.I):
        return "checksum"
    if re.search(r"Linux is required|(?:arm64|ARM) architecture is required|"
                 r"unsupported platform: (?:platform|disabled)", log, re.I):
        return "platform"
    if re.search(r"requires? (?:a newer )?Xcode|Xcode.app .* is required|"
                 r"Swift tools version|Xcode 26|selected Xcode does not provide", log, re.I):
        return "toolchain"
    if re.search(r"could not download sources|curl: \(\d+\)|HTTP(?:/\S+)? [45]\d\d|"
                 r"temporary failure in name resolution|connection (?:timed out|reset)|"
                 r"could not resolve host|failed to download|RPC failed|Socket::ResolutionError|"
                 r"Network error while fetching|ENOTFOUND|read tcp [^\n]+(?:timed out|reset by peer)|"
                 r"Failed to open TCP connection to [^\n]+(?:execution expired|timed out)", log, re.I):
        return "network"
    if re.search(r"no space left on device|runner has received a shutdown|"
                 r"could not inspect Homebrew dependencies|unable to access|"
                 r"homebrew-core.*No such file or directory", log, re.I):
        return "infrastructure"
    if "bottle build started:" not in log:
        return "infrastructure"
    return "build"


def job_result(job: dict, diagnostic: str | None) -> str:
    conclusion = job.get("conclusion")
    if conclusion == "cancelled":
        return "cancelled"
    steps = {s["name"]: s.get("conclusion") for s in job.get("steps", [])}
    if conclusion == "timed_out" and steps.get("Build and bottle") in {"cancelled", "failure"}:
        return "timeout"
    if steps.get("Build and bottle") == "failure":
        if diagnostic in PENALTIES | TRANSIENT:
            return diagnostic
        return "unclassified"
    if conclusion == "success":
        return "success"
    return "infrastructure"


def reconcile(plan, jobs, diagnostics, final, policy, state, failures, today):
    by_name = {}
    for job in jobs:
        match = re.search(r"(?:^| / )wave[0-4] / ([^/ ]+)$", job["name"])
        if match:
            by_name[match[1]] = job
    results = {}
    for name, info in plan["selected"].items():
        job = by_name.get(name)
        if final.get(name) == info["version"]:
            failures.pop(name, None)
            state.get("pending", {}).pop(name, None)
            results[name] = "published"
            if job and job["conclusion"] == "success" and (seconds := elapsed_seconds(job)):
                costs = state.setdefault("minutes", {})
                previous = costs.get(name, policy["default_minutes"])
                # Smooth successful runtimes, excluding queued and cancelled work.
                costs[name] = max(1, math.ceil((previous + seconds / 60) / 2))
            continue
        if not job:
            results[name] = "not run"
            continue
        kind = job_result(job, diagnostics.get(name))
        results[name] = "unpublished" if kind == "success" else kind
        if kind not in PENALTIES:
            continue
        key = {"version": info["version"], "recipe": info["recipe"],
               "environment": plan["environment"]}
        previous = failures.get(name, {})
        if previous.get("job_id") == job["id"]:
            continue
        same = all(previous.get(k) == value for k, value in key.items())
        count = (previous["count"] if same else 0) + 1
        delays = policy["cooldown_days"]
        retry = today + timedelta(days=delays[min(count, len(delays)) - 1])
        failures[name] = {
            **key, "kind": kind, "count": count,
            "retry_on": None if kind in {"checksum", "platform"} else retry.isoformat(),
            "job_id": job["id"], "url": job["html_url"],
        }
    return results


def outstanding_artifacts(results, items, run):
    waves = {}
    for item in items:
        match = re.fullmatch(r"bottles-(wave[0-4])-(.+)", item["name"])
        if not match or item["expired"] or results.get(match[2]) != "unpublished":
            continue
        entry = waves.setdefault(match[1], {"count": 0, "run": run, "expires_at": item["expires_at"]})
        entry["count"] += 1
        entry["expires_at"] = min(entry["expires_at"], item["expires_at"])
    return waves


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    diagnose = sub.add_parser("diagnose")
    diagnose.add_argument("log", type=Path)
    diagnose.add_argument("output", type=Path)
    update = sub.add_parser("update")
    update.add_argument("--plan", type=Path, required=True)
    update.add_argument("--jobs", type=Path, required=True)
    update.add_argument("--diagnostics", type=Path, required=True)
    update.add_argument("--context", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "diagnose":
        # Never forward raw build logs or arbitrary runner-supplied text.
        with args.log.open("rb") as handle:
            start = handle.read(64000)
            handle.seek(max(len(start), args.log.stat().st_size - 128000))
            kind = classify((start + handle.read()).decode(errors="replace"), args.output.stem)
        save(args.output, {"kind": kind})
        print(f"Build failure classification: {kind}")
        return

    jobs = jobs_from(json.loads(args.jobs.read_text()))
    plan = json.loads(args.plan.read_text())
    policy = json.loads(POLICY.read_text())
    state = json.loads(STATE.read_text())
    failures = json.loads(FAILURES.read_text())
    diagnostics = read_diagnostics(args.diagnostics)
    final = manifest_versions(REPO / "manifest")
    results = reconcile(plan, jobs, diagnostics, final, policy, state, failures,
                        datetime.now(timezone.utc).date())
    save(FAILURES, failures)
    save(STATE, state)
    counts = dict(sorted(Counter(results.values()).items()))
    context = json.loads(args.context.read_text())
    context["refresh"] = {
        "counts": counts, "deferred": plan["deferred"],
        "blockers": {n: {**entry, "result": results[n]}
                     for n, entry in plan.get("blockers", {}).items()},
        "issues": {n: r for n, r in results.items() if r != "published"},
        "reserved": plan.get("reserved"),
    }
    if "unpublished" in counts and (run := os.getenv("GITHUB_RUN_ID")):
        try:
            pages = json.loads(subprocess.check_output([
                "gh", "api", "--paginate", "--slurp",
                f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run}/artifacts?per_page=100",
            ], timeout=90))
            context["refresh"]["artifacts"] = outstanding_artifacts(
                results, (a for page in pages for a in page["artifacts"]), run)
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            print("::warning::Cannot resolve artifact expiry. Check the run before recovery.")
    save(args.context, context)
    print(f"Refresh results: {counts}")


if __name__ == "__main__":
    main()
