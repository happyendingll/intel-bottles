import copy
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import brewinfo
from build_outcomes import classify, job_result, jobs_from, reconcile
from update_prewarm_failures import prewarm_outcomes
from filter_unbottled import todo
from plan_targets import POLICY, make_plan
from refresh_policy import block_reason, due_on, levels, tier


DAY = date(2026, 12, 18)


def node(*deps, bottled=False, unsupported=None):
    return {"version": "2", "recipe": "abc", "bottled": bottled,
            "unsupported": unsupported, "deps": list(deps)}


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads(POLICY.read_text())
        self.graph = {}
        self.state = {}
        self.failures = {}

    def plan(self, *names, today=DAY, manual=False):
        with patch.object(brewinfo, "bottle_graph", return_value=self.graph):
            return make_plan(list(names), list(names) if manual else [], self.policy,
                             self.state, self.failures, {"excluded"}, today)

    def test_intervals_are_stable_and_cover_all_weekdays(self):
        self.assertEqual(tier("openssl@4", self.policy), "daily")
        self.assertEqual(tier("llvm@22", self.policy), "manual")
        self.assertEqual(tier("go@1.26", self.policy), "frequent")
        self.assertEqual(due_on("git", DAY, self.policy), DAY)
        days = {due_on(f"tool{i}", DAY, self.policy) for i in range(300)}
        self.assertEqual(days, {DAY + timedelta(days=i) for i in range(7)})
        for day in days:
            self.assertLess((due_on("gh", day, self.policy) - day).days, 3)

    def test_oldest_due_advances_behind_daily_roots(self):
        self.graph = {n: node() for n in ("old", "gh", "git")}
        self.state = {"pending": {"old": "2026-11-01", "gh": "2026-12-10"}}
        self.policy["daily_limit"] = 2
        plan = self.plan("old", "gh", "git")
        self.assertEqual(set(plan["selected"]), {"git", "old"})
        self.assertEqual(plan["deferred"], {"gh": "budget"})
        self.assertEqual(self.state["pending"]["gh"], "2026-12-10")

    def test_second_run_same_day_respects_both_caps(self):
        self.graph = {"git": node(), "curl": node(), "openssl": node()}
        self.state = {"minutes": {"curl": 100}}
        self.policy["runner_minutes"] = 50
        plan = self.plan("curl", "git", "openssl")
        self.assertEqual(set(plan["selected"]), {"git", "openssl"})
        self.assertEqual(plan["reserved"]["minutes"], 48)
        self.assertFalse(self.plan("git")["selected"])
        self.assertIn("git", self.plan("git", today=DAY + timedelta(days=1))["selected"])
        self.policy["daily_limit"] = 257
        with self.assertRaises(ValueError):
            self.plan("git")

    def test_dependency_budget_even_if_not_a_target(self):
        self.graph = {"git": node("bottled"), "curl": node("z"),
                      "bottled": node("z", bottled=True), "z": node("base"), "base": node()}
        self.policy["daily_limit"] = 3
        plan = self.plan("git", "curl")
        self.assertEqual(plan["waves"], {0: ["base"], 1: ["z"], 2: ["curl"]})
        self.assertEqual(plan["deferred"], {"git": "budget"})
        self.assertEqual(plan["estimated_minutes"], 72)
        self.assertEqual(todo("git", self.graph, False), ["base", "z", "git"])
        with self.assertRaisesRegex(SystemExit, "waiting for unbottled"):
            todo("git", self.graph, True)
        self.graph["z"]["bottled"] = self.graph["base"]["bottled"] = True
        self.assertEqual(todo("git", self.graph, True), ["git"])

    def test_shared_dependencies_once_and_no_duplicate_charge(self):
        self.graph = {"curl": node("lib"), "git": node("lib"), "lib": node()}
        plan = self.plan("git", "lib", "curl", "curl")
        self.assertEqual(plan["waves"], {0: ["lib"], 1: ["curl", "git"]})
        self.assertEqual(plan["reserved"]["jobs"], 3)

    def test_transitive_exclusion_platform_and_manual_only(self):
        for name in ["excluded", "hcxtools", "llvm@22"]:
            self.graph = {"git": node("intermediate"), "intermediate": node(name, bottled=True),
                          name: node(unsupported="platform" if name == "hcxtools" else None)}
            plan = self.plan("git", name)
            self.assertFalse(plan["selected"])
            self.assertEqual(plan["deferred"]["git"], f"blocked by {name}")
        self.graph["llvm@22"]["bottled"] = True
        self.assertIn("git", self.plan("git")["selected"])

    def test_prioritize_shared_toolchain_before_consumers_and_charge_once(self):
        self.graph = {"git": node("rust", "libgit2@1.9"), "curl": node("rust"),
                      "rust": node("libgit2@1.9"), "libgit2@1.9": node(), "cmake": node()}
        self.state["minutes"] = {"rust": 74}
        self.policy["daily_limit"] = 2
        plan = self.plan("cmake", "git", "rust", "curl")
        self.assertEqual(plan["waves"], {0: ["libgit2@1.9"], 1: ["rust"]})
        self.assertEqual(plan["blockers"]["rust"], {"wave": 1, "consumers": 2})
        self.assertEqual(plan["blockers"]["libgit2@1.9"]["consumers"], 2)
        self.assertEqual(plan["estimated_minutes"], 174)
        self.assertFalse(self.plan("curl")["selected"])

    def test_only_needed_toolchains_and_exact_names_are_automatic(self):
        self.graph = {"rust": node("newlib"), "newlib": node(), "git": node("rust@1.0"),
                      "rust@1.0": node(), "curl": node("rust")}
        self.assertEqual(self.plan("rust")["deferred"], {"rust": "manual"})
        self.assertFalse(self.plan("git")["selected"])
        self.assertEqual(self.plan("curl", "rust")["waves"], {0: ["newlib"], 1: ["rust"], 2: ["curl"]})
        self.assertEqual(self.plan("rust", manual=True)["waves"], {0: ["rust"]})

    def test_manual_toolchains_can_be_opted_out_without_affecting_other_dependencies(self):
        self.graph = {"git": node("rust"), "rust": node(), "curl": node("base"), "base": node()}
        self.policy["auto_blocker_minutes"] = {}
        plan = self.plan("git", "curl", "rust")
        self.assertEqual(plan["waves"], {0: ["base"], 1: ["curl"]})
        self.assertEqual(plan["deferred"], {"git": "blocked by rust", "rust": "manual"})
        for config in ({"rust": 0}, {"rust": True}, {"curl": 5}):
            self.policy["auto_blocker_minutes"] = config
            with self.assertRaisesRegex(ValueError, "auto_blocker_minutes"):
                self.plan("git")

    def test_toolchain_requires_a_due_eligible_consumer(self):
        later = next(n for n in (f"pkg{i}" for i in range(30)) if due_on(n, DAY, self.policy) > DAY)
        self.graph = {"rust": node(), later: node("rust"), "git": node("rust", "excluded"),
                      "excluded": node(), "curl": node("rust", unsupported="platform")}
        plan = self.plan(later, "git", "curl", "rust")
        self.assertFalse(plan["selected"])
        self.assertFalse(plan["blockers"])
        self.assertEqual(plan["deferred"]["rust"], "manual")

    def test_auto_blockers_respect_failures_and_new_revision(self):
        self.graph = {"git": node("rust"), "rust": node("libgit2@1.9"), "libgit2@1.9": node()}
        for name in ("rust", "libgit2@1.9"):
            for kind in ("build", "checksum", "platform"):
                self.failures = {name: dict(version="2", recipe="abc", environment=self.policy["environment"],
                                            kind=kind, retry_on="2026-12-20")}
                self.assertFalse(self.plan("git")["selected"])
        self.graph["libgit2@1.9"]["version"] = "2_1"
        plan = self.plan("git")
        self.assertEqual(plan["waves"], {0: ["libgit2@1.9"], 1: ["rust"], 2: ["git"]})
        self.assertFalse(self.failures)

    def test_expensive_blocker_never_overruns_budget_or_rebuilds_bottled_tools(self):
        self.graph = {"git": node("rust"), "rust": node("llvm"), "llvm": node(bottled=True)}
        self.policy["runner_minutes"] = 149
        self.assertFalse(self.plan("git")["selected"])
        self.policy["runner_minutes"] = 150
        self.assertEqual(self.plan("git")["waves"], {0: ["rust"]})
        self.graph["rust"]["bottled"] = True
        self.assertEqual(self.plan("git", today=DAY + timedelta(days=1))["waves"], {0: ["git"]})

    def test_shared_dependency_with_more_consumers_wins(self):
        self.policy.update(daily_limit=1, regular_days=1)
        self.graph = {"z": node(), "a": node(), "pkg1": node("a", "z"), "pkg2": node("a", "z"),
                      "pkg3": node("z")}
        plan = self.plan("pkg1", "pkg2", "pkg3")
        self.assertEqual(plan["waves"], {0: ["z"]})
        self.assertEqual(plan["blockers"], {"z": {"consumers": 3, "wave": 0}})

    def test_limits_on_depth_and_cycles(self):
        self.assertEqual(levels({"a": {"b"}, "b": {"a"}, "free": set()}), {"free": 0})
        self.graph = {str(i): node(str(i-1)) if i else node() for i in range(6)}
        self.policy["regular_days"] = 1
        plan = self.plan(*self.graph)
        self.assertEqual(len(plan["waves"]), 5)
        self.assertEqual(plan["deferred"], {"5": "depth or cycle"})
        self.assertNotIn("5", plan["selected"])

    def test_deep_untracked_prerequisites_make_progress_across_days(self):
        self.graph = {str(i): node(str(i-1)) if i else node() for i in range(7)}
        self.policy.update(regular_days=1, daily_limit=3)
        for i, expected in enumerate((["0", "1", "2"], ["3", "4", "5"], ["6"])):
            plan = self.plan("6", today=DAY + timedelta(days=i))
            self.assertEqual(list(plan["selected"]), expected)
            self.assertEqual(plan["waves"], {j: [n] for j, n in enumerate(expected)})
            for name in expected:
                self.graph[name]["bottled"] = True
        self.assertFalse(plan["deferred"])

    def test_manual_cycle_never_starts_after_an_empty_wave(self):
        self.graph = {"a": node("b"), "b": node("a"), "c": node()}
        self.assertEqual(self.plan("a", "b", manual=True)["waves"], {0: ["a", "b"]})
        self.assertEqual(self.plan("a", "b", "c", manual=True)["waves"],
                         {0: ["c"], 1: ["a", "b"]})
        self.assertFalse(self.plan("a", "b")["selected"])

    def test_manual_and_invalid_inputs(self):
        self.graph = {"llvm": node()}
        self.assertIn("llvm", self.plan("llvm", manual=True)["selected"])
        self.assertEqual(self.state, {})
        for invalid in ["a;echo", "--flag", "other/tap/formula", "a/b", "$(id)"]:
            with self.assertRaises(ValueError):
                self.plan(invalid, manual=True)
        with self.assertRaises(ValueError):
            self.plan(*map(str, range(257)), manual=True)

    def test_large_queue_respects_matrix_limit(self):
        self.policy["regular_days"] = 1
        self.graph = {f"pkg-{i}": node() for i in range(700)}
        plan = self.plan(*self.graph)
        self.assertEqual(len(plan["waves"][0]), 110)
        self.assertEqual(len(plan["deferred"]), 590)

    def test_reconciled_costs_cooldown_and_manual_success(self):
        self.graph = {"git": node()}
        plan = self.plan("git")
        job = {"name": "wave 0 / wave0 / git", "html_url": "https://example.test/job",
               "conclusion": "failure", "steps": [{"name": "Build and bottle", "conclusion": "failure"}]}
        for index, delay in enumerate((1, 3, 7, 30, 30)):
            job["id"] = index + 10
            for _ in range(2):
                result = reconcile(plan, [job], {"git": "build"}, {}, self.policy, self.state,
                                   self.failures, DAY)
            self.assertEqual(result["git"], "build")
            entry = self.failures["git"]
            self.assertEqual(entry["count"], index + 1)
            self.assertEqual(entry["retry_on"], str(DAY + timedelta(days=delay)))
            self.assertEqual(self.plan("git")["deferred"]["git"], "cooldown")
            self.assertIn("git", self.plan("git", today=DAY + timedelta(days=delay))["selected"])
        job.update(conclusion="success", started_at="2026-12-18T10:00:00Z",
                   completed_at="2026-12-18T10:30:00Z")
        reconcile(plan, [job], {}, {"git": "2"}, self.policy, self.state, self.failures, DAY)
        self.assertFalse(self.failures)
        self.assertNotIn("git", self.state["pending"])
        self.assertEqual(self.state["minutes"]["git"], 27)

    def test_checksum_cannot_be_retried_by_waiting(self):
        info = node()
        failure = dict(version="2", recipe="abc", environment="v1", kind="checksum", retry_on=None)
        self.assertEqual(block_reason(failure, info, "v1", DAY + timedelta(days=90)), "checksum")
        for change in [{"version": "3"}, {"recipe": "x"}]:
            self.assertFalse(block_reason(failure, info | change, "v1", DAY))
        self.assertFalse(block_reason(failure, info, "v2", DAY))
        self.graph = {"git": node("lib"), "lib": info}
        self.policy["environment"] = "v1"
        self.failures["lib"] = copy.deepcopy(failure)
        self.assertEqual(self.plan("git")["deferred"]["git"], "blocked by lib")
        self.graph["lib"]["recipe"] = "new-hash"
        self.assertIn("git", self.plan("git")["selected"])
        self.assertFalse(self.failures)

    def test_diagnostics(self):
        cases = {
            "fatal: could not inspect Homebrew dependencies": "infrastructure",
            "Formula gnmic (0.50.0) reports different checksum: xxx": "checksum",
            "hcxtools: Linux is required for this software.": "platform",
            "Swift tools version 6.2 but the installed version is 6.1": "toolchain",
            "waiting for unbottled dependencies: rust": "dependency",
            "bottle build started: a\nmake: *** Error 1": "build",
            "curl: (28) Timeout": "network",
            "HTTP 502": "network",
        }
        for text, expected in cases.items():
            self.assertEqual(classify(text), expected)
        self.assertEqual(job_result({"conclusion": "cancelled"}, "build"), "cancelled")
        self.assertEqual(job_result({"conclusion": "failure", "steps": [
            {"name": "Upload bottles", "conclusion": "failure"}]}, "build"), "infrastructure")

    def test_do_not_suspend_a_root_for_its_dependency(self):
        log = "Formula beagle (4.2.0) reports different checksum: b62bcfce"
        self.assertEqual(classify(log, "beagle"), "checksum")
        self.assertEqual(classify(log, "mrbayes"), "dependency")
        self.assertEqual(classify("bottle build started: beagle\nError: install", "mrbayes"), "dependency")
        self.assertEqual(classify("bottle build started: beagle\nbottle build started: mrbayes\nError: install",
                                  "mrbayes"), "build")

    def test_prewarm_uses_only_confirmed_failures_and_published_successes(self):
        def job(name, result="failure", step="failure", wave=0):
            return {"name": f"wave {wave} / warm-wave{wave} / {name}", "conclusion": result,
                    "steps": [{"name": "Build and bottle", "conclusion": step}]}
        jobs = jobs_from([{"jobs": [job("ok", "success", "success"), job("transient"),
                                    job("no-runner", "cancelled", "cancelled"), job("unclassified")]},
                          {"jobs": [job("bad"), job("not-yet", wave=1),
                                    job("time", "timed_out", "cancelled")]}])
        diagnostics = {"transient": "network", "bad": "build", "not-yet": "checksum"}
        self.assertEqual(prewarm_outcomes("warm-wave0", jobs, diagnostics, True), ({"bad", "time"}, {"ok"}))
        self.assertEqual(prewarm_outcomes("warm-wave0", jobs, diagnostics, False), ({"bad", "time"}, set()))
        with self.assertRaises(ValueError):
            jobs_from([{"unexpected": "shape"}])

    def test_infrastructure_and_unpublished_success_are_never_penalized(self):
        self.graph = {"git": node()}
        plan = self.plan("git")
        for status, result in (("success", "unpublished"), ("cancelled", "cancelled"),
                               ("failure", "infrastructure")):
            job = {"name": "wave 0 / wave0 / git", "conclusion": status}
            self.assertEqual(reconcile(plan, [job], {}, {}, self.policy, self.state,
                                       self.failures, DAY), {"git": result})
            self.assertFalse(self.failures)
            self.assertIn("git", self.state["pending"])
