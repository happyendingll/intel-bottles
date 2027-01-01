"""Retry only control jobs GitHub explicitly failed to assign to a runner."""

import json
import os
import re
import subprocess
from pathlib import Path

WORKFLOWS = {".github/workflows/sync-fork.yml": "sync",
             ".github/workflows/build-bottles.yml": "plan",
             ".github/workflows/recover-bottles.yml": "recover"}


def choose(run, repo, jobs, annotations, artifacts):
    path = run["path"]
    if (run["status"] != "completed" or run["conclusion"] != "failure"
            or run["run_attempt"] != 1 or path not in WORKFLOWS
            or run["head_branch"] != "main" or (run.get("head_repository") or {}).get("full_name") != repo
            or run["event"] not in {"workflow_dispatch", "schedule", "workflow_run"}):
        return None
    for job in jobs:
        if (job["run_id"] != run["id"] or job.get("run_attempt") != 1
                or job.get("runner_id", -1) not in (0, None) or job.get("runner_name")
                or job.get("steps") != []
                or job["conclusion"] not in ("failure", "cancelled")):
            continue
        control = WORKFLOWS[path]
        publish = re.fullmatch(r"wave ([0-4]) / publish (wave\1)", job["name"]) if control == "plan" else None
        recovery = control == "recover" and re.fullmatch(r"recover / publish wave[0-4]", job["name"])
        if not (publish or recovery or (control != "recover" and job["name"] == control)):
            continue
        if not any("not acquired by Runner of type hosted" in entry["message"]
                   for entry in annotations(job["id"])):
            continue
        if publish:
            wave = publish[2]
            live = {a["name"] for a in artifacts() if not a["expired"]}
            if not any(name.startswith(f"bottles-{wave}-") for name in live):
                return None
            # Do not re-run the build matrix or downstream waves against a newer snapshot.
            inputs = {"run_id": str(run["id"]), "wave": wave}
            # Automatic waves have one pair per job and an Intel plan. Manual
            # jobs may also contain unplanned dependencies and require Homebrew.
            if run["event"] in {"workflow_run", "schedule"} and "pipeline-context" in live:
                inputs["exact_snapshot"] = True
            return ("actions/workflows/recover-bottles.yml/dispatches",
                    {"ref": "main", "inputs": inputs})
        if any(j["id"] != job["id"] and j["conclusion"] != "skipped"
               and not (control == "plan" and run["event"] == "schedule"
                        and j.get("name") == "check budget catch-up" and j["conclusion"] == "success")
               for j in jobs):
            return None
        return (f"actions/jobs/{job['id']}/rerun", {})
    return None


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    source = event["workflow_run"]
    base = f"repos/{repo}/"
    endpoint = f"actions/runs/{source['id']}"

    def get(path, pages=False):
        args = ["gh", "api", base + path]
        if pages:
            args.extend(["--paginate", "--slurp"])
        return json.loads(subprocess.check_output(args))

    run = get(endpoint)
    if run["run_attempt"] != source["run_attempt"] or run["head_sha"] != source["head_sha"]:
        print("Source has already changed")
        return
    jobs = [j for page in get(endpoint + "/jobs?per_page=100", True) for j in page["jobs"]]
    action = choose(run, repo, jobs, lambda job: get(f"check-runs/{job}/annotations"),
                    lambda: (a for page in get(endpoint + "/artifacts?per_page=100", True)
                             for a in page["artifacts"]))
    message = f"Run {run['id']} — no eligible unassigned control job"
    if action:
        path, payload = action
        subprocess.run(["gh", "api", "-X", "POST", base + path, "--input", "-"],
                       input=json.dumps(payload), text=True, check=True)
        message = f"Run {run['id']} — requested {path} {payload}"
    print(message)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
        print(message, file=stream)


if __name__ == "__main__":
    main()
