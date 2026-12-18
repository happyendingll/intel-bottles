#!/usr/bin/env python3
"""Update the optional prewarm quarantine from GitHub Actions job results."""

import argparse
import json
from pathlib import Path

from build_outcomes import PENALTIES, job_result, jobs_from, read_diagnostics
from plan_targets import REPO, read_list

FAILURES = REPO / "prewarm-failures.txt"


def prewarm_outcomes(stage, jobs, diagnostics, published):
    marker = f" / {stage} / "
    failed: set[str] = set()
    succeeded: set[str] = set()
    for job in jobs:
        name = str(job.get("name") or "")
        if marker not in name:
            continue
        formula = name.rsplit(" / ", 1)[-1]
        kind = job_result(job, diagnostics.get(formula))
        if kind in PENALTIES:
            failed.add(formula)
        elif published and kind == "success":
            succeeded.add(formula)
    return failed, succeeded


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True)
    parser.add_argument("--jobs-json", type=Path, required=True)
    parser.add_argument("--diagnostics", type=Path, required=True)
    parser.add_argument("--published", action="store_true")
    args = parser.parse_args()

    jobs = jobs_from(json.loads(args.jobs_json.read_text()))
    failed, succeeded = prewarm_outcomes(
        args.stage, jobs, read_diagnostics(args.diagnostics), args.published
    )
    quarantined = set(read_list(FAILURES))
    quarantined.difference_update(succeeded)
    quarantined.update(failed)
    header = [
        "# Optional Formulae quarantined after a failed or timed-out prewarm job.",
        "# A successful manual warm-bottles retry removes the Formula automatically.",
        "",
    ]
    FAILURES.write_text("\n".join(header + sorted(quarantined)) + "\n")
    print(
        f"prewarm outcomes for {args.stage}: {len(succeeded)} succeeded, "
        f"{len(failed)} failed, {len(quarantined)} quarantined"
    )


if __name__ == "__main__":
    main()
