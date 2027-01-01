"""Run a missed sync plan once after its UTC budget day has passed."""

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path


def record(state, plan, event, candidate):
    """Commit the missed decision or its consumption with the reservation."""
    if plan["manual"]:
        return
    state.pop("budget_catchup", None)
    reserved = plan["reserved"]
    waiting = sum(reason == "budget" for reason in plan["deferred"].values())
    if event == "workflow_run" and not plan["selected"] and waiting and reserved["jobs"] > 0:
        state["budget_catchup"] = {
            "day": reserved["day"], "candidate": candidate, "waiting": waiting,
        }


def check(state, candidate, today):
    missed = state.get("budget_catchup")
    reserved = state.get("reserved", {})
    if not missed or not missed["waiting"]:
        return False, "没有因预算不足而零开工的同步计划"
    if not candidate or missed["candidate"] != candidate:
        return False, "候选提交已变化，等待新计划"
    if reserved.get("day") != missed["day"] or not reserved.get("jobs"):
        return False, "预算记录已更新，跳过旧计划"
    if date.fromisoformat(missed["day"]) >= today:
        return False, "尚未跨过 UTC 预算日"
    return True, f"{missed['day']} 有 {missed['waiting']} 个包因预算推迟，按新预算重新规划"


if __name__ == "__main__":
    eligible, reason = check(json.loads(Path("refresh-state.json").read_text()),
                             Path("candidate.txt").read_text().strip(), datetime.now(timezone.utc).date())
    print(reason)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print(f"eligible={json.dumps(eligible)}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(f"### 预算补跑检查\n\n{reason}", file=summary)
