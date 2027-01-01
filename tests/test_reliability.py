import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from retry_unassigned import choose
from build_outcomes import classify, outstanding_artifacts

REPO = "owner/intel-bottles"
RUN = dict(id=42, status="completed", conclusion="failure", run_attempt=1, event="workflow_run",
           head_branch="main", head_repository={"full_name": REPO}, path=".github/workflows/build-bottles.yml")
JOB = dict(id=123, run_id=42, run_attempt=1, runner_id=0, steps=[], conclusion="cancelled", name="plan")
ART = dict(name="bottles-wave0-example", expired=False, expires_at="2027-01-05T00:07:25Z")


def pick(job=JOB, run=RUN, items=(ART,), extra=(), message="The job was not acquired by Runner of type hosted"):
    return choose(run, REPO, [job, *extra], lambda _: [{"message": message}], lambda: items)


class ReliabilityTests(unittest.TestCase):
    def test_control_job_only_when_never_started(self):
        self.assertEqual(pick(), ("actions/jobs/123/rerun", {}))
        for fields in ({"name": "wave 0 / wave0 / go"}, {"steps": [{}]}, {"runner_id": 5}, {"run_id": 1}):
            self.assertIsNone(pick(JOB | fields))
        for fields in ({"run_attempt": 2}, {"head_branch": "other"}, {"head_repository": {}},
                       {"conclusion": "cancelled"}, {"event": "pull_request"}):
            self.assertIsNone(pick(run=RUN | fields))
        self.assertIsNone(pick(message="cancelled"))
        self.assertIsNone(pick(extra=[dict(id=124, conclusion="success")]))
        for workflow, name in (("sync-fork", "sync"), ("recover-bottles", "recover / publish wave2")):
            self.assertTrue(pick(JOB | dict(name=name), RUN | dict(path=f".github/workflows/{workflow}.yml",
                                                                    event="workflow_dispatch")))

    def test_unassigned_can_be_null_but_must_be_confirmed(self):
        job = JOB | dict(runner_id=None, runner_name=None)
        self.assertEqual(pick(job), ("actions/jobs/123/rerun", {}))
        self.assertIsNone(pick(job, message=""))
        self.assertIsNone(pick(job | dict(conclusion=None)))
        self.assertIsNone(pick(job | dict(runner_name="assigned")))
        self.assertIsNone(pick({k: v for k, v in job.items() if k != "runner_id"}))

    def test_publish_dispatches_recovery_only(self):
        job = JOB | dict(name="wave 0 / publish wave0")
        action, body = pick(job)
        self.assertEqual(action, "actions/workflows/recover-bottles.yml/dispatches")
        self.assertEqual(body, {"ref": "main", "inputs": {"run_id": "42", "wave": "wave0"}})
        artifacts = [ART, ART | dict(name="pipeline-context")]
        _, auto = pick(job, items=artifacts)
        self.assertTrue(auto["inputs"]["exact_snapshot"])
        _, manual = pick(job, RUN | dict(event="workflow_dispatch"), items=artifacts)
        self.assertNotIn("exact_snapshot", manual["inputs"])
        self.assertIsNone(pick(job, items=[ART | dict(expired=True)]))
        self.assertIsNone(pick(job | dict(name="wave 1 / publish wave1")))
        self.assertIsNone(pick(job | dict(name="wave 0 / publish wave1")))

    def test_scheduled_plan_can_retry_after_only_the_read_only_check(self):
        run = RUN | dict(event="schedule")
        check = dict(id=124, name="check budget catch-up", conclusion="success")
        self.assertEqual(pick(run=run, extra=[check]), ("actions/jobs/123/rerun", {}))
        self.assertIsNone(pick(run=run, extra=[check | dict(name="other")]))
        self.assertIsNone(pick(extra=[check]))
        job = JOB | dict(name="wave 0 / publish wave0")
        _, body = pick(job, run, items=[ART, ART | dict(name="pipeline-context")])
        self.assertTrue(body["inputs"]["exact_snapshot"])

    def test_expiry_is_scoped_to_live_unpublished_items(self):
        items = [ART, ART | dict(expired=True), ART | dict(name="diagnostic-wave0-example"),
                 ART | dict(name="bottles-wave0-done"), ART | dict(name="bottles-wave0-another", expires_at="2027-01-04")]
        self.assertEqual(outstanding_artifacts({"example": "unpublished", "another": "unpublished",
                                                "done": "published"}, items, "42"),
                         {"wave0": {"count": 2, "run": "42", "expires_at": "2027-01-04"}})

    def test_transient_downloads_do_not_poison_cooldown(self):
        for message in ("Socket::ResolutionError", "Network error while fetching",
                        "read tcp 1.2.3.4:443: read: operation timed out", "ENOTFOUND"):
            text = "bottle build started: test\n" + message
            self.assertEqual(classify(text), "network")
            self.assertEqual(classify(text + "\nchecksum mismatch"), "checksum")
