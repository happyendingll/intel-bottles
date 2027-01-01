import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from budget_catchup import check, record
import plan_targets as planner


DAY = date(2026, 12, 31)
NEXT = date(2027, 1, 1)
REV = "a" * 40


class BudgetCatchupTests(unittest.TestCase):
    def setUp(self):
        self.state = {"reserved": {"day": DAY.isoformat(), "jobs": 110, "minutes": 2265}}
        self.plan = {"reserved": self.state["reserved"], "manual": False, "selected": {},
                     "deferred": {"rust": "budget", "pkg": "not due"}}

    def test_only_zero_work_from_a_budget_blocked_sync_qualifies(self):
        for changes in ({"manual": True}, {"selected": {"other": {}}},
                        {"deferred": {"rust": "cooldown"}}, {"deferred": {}},
                        {"reserved": self.state["reserved"] | {"jobs": 0}}):
            record(self.state, self.plan | changes, "workflow_run", REV)
            self.assertNotIn("budget_catchup", self.state)
        for event in ("schedule", "workflow_dispatch"):
            record(self.state, self.plan, event, REV)
            self.assertNotIn("budget_catchup", self.state)

    def test_new_day_same_candidate_and_no_new_reservation(self):
        record(self.state, self.plan, "workflow_run", REV)
        self.assertEqual(self.state["budget_catchup"]["waiting"], 1)
        self.assertFalse(check(self.state, REV, DAY)[0])
        self.assertFalse(check(self.state, "b" * 40, NEXT)[0])
        self.assertTrue(check(self.state, REV, NEXT)[0])
        self.state["reserved"] = {"day": NEXT.isoformat(), "jobs": 1, "minutes": 30}
        self.assertFalse(check(self.state, REV, NEXT)[0])

    def test_consumption_and_no_recursive_catchup(self):
        for event in ("workflow_dispatch", "schedule", "workflow_run"):
            record(self.state, self.plan, "workflow_run", REV)
            record(self.state, self.plan | {"selected": {"rust": {}}}, event, REV)
            self.assertFalse(check(self.state, REV, NEXT)[0])
        record(self.state, self.plan, "workflow_run", REV)
        record(self.state, self.plan, "schedule", REV)
        self.assertNotIn("budget_catchup", self.state)

    def test_real_planner_reserves_once_and_rejects_a_stale_job_rerun(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            repo = Path(directory)
            state = repo / "refresh-state.json"
            state.write_text(json.dumps(self.state))
            (repo / "candidate.txt").write_text(REV)
            (repo / "targets.txt").write_text("git\n")
            failures = repo / "build-failures.json"
            failures.write_text("{}")
            graph = {"git": dict(version="1", recipe="abc", deps=[], bottled=False, unsupported=None)}
            stack.enter_context(patch.multiple(planner, REPO=repo, STATE=state, FAILURES=failures))
            stack.enter_context(patch.object(planner.brewinfo, "bottle_graph", return_value=graph))
            stack.enter_context(patch.object(sys, "argv", ["plan_targets.py", "--reserve"]))
            stack.enter_context(patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_run",
                                "OVERRIDE": "", "GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            clock = stack.enter_context(patch.object(planner, "datetime"))
            clock.now.return_value.date.return_value = DAY
            planner.main()
            self.assertTrue(check(json.loads(state.read_text()), REV, NEXT)[0])
            os.environ["GITHUB_EVENT_NAME"] = "schedule"
            clock.now.return_value.date.return_value = NEXT
            planner.main()
            saved = json.loads(state.read_text())
            self.assertEqual(saved["reserved"], {"day": NEXT.isoformat(), "jobs": 1, "minutes": 24})
            self.assertNotIn("budget_catchup", saved)
            with self.assertRaisesRegex(SystemExit, "Refusing"):
                planner.main()
            self.assertEqual(json.loads(state.read_text()), saved)
