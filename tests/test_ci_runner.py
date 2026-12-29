"""Offline tests for the GitLab parent/child verification contract."""

import importlib.util
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import count
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


def ci_module(name: str) -> ModuleType:
    source = Path(__file__).resolve().parents[1] / ".gitlab" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"blbot_{name}", source)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load CI script: {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


selector = ci_module("win01")
checks = ci_module("verify")
SHA = "a" * 40
PARENT = {"id": 10, "sha": SHA, "ref": "master", "project_id": 3, "source": "push"}
CHILD = {**PARENT, "id": 11, "source": "parent_pipeline"}
JOB = {
    "id": 15, "name": "verify_win01", "pipeline": CHILD, "commit": {"id": SHA},
    "runner": None, "started_at": None, "status": "pending",
}
RUNNING = {**JOB, "status": "running", "runner": {"id": 3}, "started_at": "2026-12-29T11:00:00Z"}
CANCELED = {**JOB, "status": "canceled"}
PASSED = {**RUNNING, "status": "success"}
ENV = {
    "CI_PIPELINE_ID": "10", "CI_PROJECT_ID": "3", "CI_RUNNER_ID": "1", "CI_COMMIT_SHA": SHA,
    "CI_PIPELINE_SOURCE": "push", "CI_COMMIT_BRANCH": "master", "CI_COMMIT_REF_PROTECTED": "true",
    "CI_ENVIRONMENT_NAME": "ci/runner-selection",
}


class RoutingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clock = Mock(spec_set=time)
        # Skip the waiting periods unless the test supplies a specific timeline.
        self.clock.monotonic.side_effect = count(step=60)
        self.gitlab = Mock(side_effect=self.api)
        self.enterContext(patch.multiple(
            selector, DECISION=root / "decision.json", time=self.clock, gitlab=self.gitlab,
        ))
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.job = JOB
        self.cancel_response = CANCELED
        self.cancellations = []
        self.trigger = {
            "name": "offer_win01", "status": "success", "pipeline": PARENT, "downstream_pipeline": CHILD,
        }

    def api(self, endpoint, *, cancel=False):
        if cancel:
            self.assertEqual(endpoint, "jobs/15/cancel")
            self.cancellations.append(endpoint)
            self.job = self.cancel_response
            return self.job
        if endpoint == "pipelines/10/trigger_jobs":
            return [self.trigger]
        if endpoint == "pipelines/11/jobs?include_retried=true":
            return [self.job]
        self.fail(f"Unexpected request: {endpoint}")

    @staticmethod
    def decision() -> str:
        with redirect_stdout(io.StringIO()) as output:
            selector.main("verify")
        return output.getvalue().strip()

    def test_windows_acceptance_and_completion(self):
        self.job = RUNNING
        selector.main("select")
        self.job = PASSED
        self.assertEqual(self.decision(), "windows")
        self.assertEqual(self.cancellations, [])

    def test_develop_manual_verification(self):
        os.environ.update(CI_COMMIT_BRANCH="develop", CI_PIPELINE_SOURCE="web")
        self.trigger["pipeline"] = {**PARENT, "ref": "develop", "source": "web"}
        self.trigger["downstream_pipeline"] = {**CHILD, "ref": "develop"}
        self.job = {**PASSED, "pipeline": self.trigger["downstream_pipeline"]}
        selector.main("select")
        self.assertEqual(self.decision(), "windows")

    def test_claim_on_last_read_wins(self):
        self.gitlab.side_effect = [[self.trigger], [JOB], [RUNNING]]
        selector.main("select")
        self.gitlab.side_effect = self.api
        self.assertEqual(self.cancellations, [])
        self.job = PASSED
        self.assertEqual(self.decision(), "windows")

    def test_linux_runs_only_after_unclaimed_offer_expires(self):
        self.clock.monotonic.side_effect = [0, 0, 0, 2, 15, 15]
        selector.main("select")
        self.assertEqual(self.clock.sleep.call_count, 2)
        self.assertEqual(self.decision(), "linux")
        self.assertEqual(self.cancellations, ["jobs/15/cancel"])

    def test_cancellation_race_stops_verification(self):
        for reply in (JOB, {**RUNNING, "status": "canceled"}, {**CANCELED, "id": 16}):
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                self.job, self.cancel_response = JOB, reply
                selector.main("select")
        self.assertFalse(selector.DECISION.exists())

    def test_manual_cancellation_failed_or_unrelated_job_never_authorizes_linux(self):
        for job in (CANCELED, {**RUNNING, "status": "failed"}, {**RUNNING, "runner": {"id": 1}},
                    {**JOB, "name": "other"}, {**JOB, "commit": {"id": "b" * 40}},
                    {**JOB, "pipeline": PARENT}, {**JOB, "runner_manager": {"id": 3}}):
            with self.subTest(job=job), self.assertRaises(RuntimeError):
                self.job = job
                selector.main("select")
        self.assertEqual(self.cancellations, [])

    def test_failure_after_windows_claim_blocks_production(self):
        self.job = RUNNING
        selector.main("select")
        for status in ("failed", "canceled", "skipped"):
            self.job = {**RUNNING, "status": status}
            with self.subTest(status=status), self.assertRaises(RuntimeError):
                self.decision()
        self.assertEqual(self.cancellations, [])

    def test_retry_or_stale_artifact_cannot_enable_fallback(self):
        selector.main("select")
        self.job = {**CANCELED, "id": 16}
        with self.assertRaises(RuntimeError):
            self.decision()
        self.job = CANCELED
        decision = json.loads(selector.DECISION.read_text())
        selector.DECISION.write_text(json.dumps({**decision, "parent": 9}))
        with self.assertRaises(RuntimeError):
            self.decision()

    def test_rejects_unrelated_or_unprotected_pipeline(self):
        for key, value in (("CI_COMMIT_REF_PROTECTED", "false"), ("CI_PIPELINE_SOURCE", "schedule"),
                           ("CI_ENVIRONMENT_NAME", "production"), ("CI_RUNNER_ID", "3"), ("CI_PROJECT_ID", "1")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(RuntimeError):
                selector.main("select")
        self.assertEqual(self.cancellations, [])


class RunnerTests(unittest.TestCase):
    def test_token_is_sent_only_on_valid_cancel_request_and_never_redirected(self):
        with patch.dict(os.environ, {"BLBOT_WIN01_CANCEL_TOKEN": "fixture"}), \
                patch("http.client.HTTPSConnection") as connection:
            client = connection.return_value
            client.getresponse.return_value.status = 302
            with self.assertRaises(RuntimeError):
                selector.gitlab("pipelines/10/trigger_jobs")
            self.assertNotIn("PRIVATE-TOKEN", client.request.call_args.kwargs["headers"])
            with self.assertRaises(RuntimeError):
                selector.gitlab("pipelines/10", cancel=True)
            with self.assertRaises(RuntimeError):
                selector.gitlab("jobs/15/cancel", cancel=True)
            self.assertEqual(client.request.call_count, 2)
            self.assertEqual(client.request.call_args.args, ("POST", "/api/v4/projects/3/jobs/15/cancel"))
            self.assertEqual(client.request.call_args.kwargs["headers"]["PRIVATE-TOKEN"], "fixture")
            connection.assert_called_with("gitlab.peakswinds.com", timeout=6)

    def test_missing_token_stops_cancellation_before_network(self):
        with patch.dict(os.environ, {}, clear=True), patch("http.client.HTTPSConnection") as conn:
            with self.assertRaisesRegex(RuntimeError, "BLBOT_WIN01_CANCEL_TOKEN"):
                selector.gitlab("jobs/15/cancel", cancel=True)
            conn.assert_not_called()

    def test_linux_rejects_root(self):
        with patch.dict(os.environ, {"CI_RUNNER_ID": "1"}), patch("sys.platform", "linux"), \
                patch.object(os, "geteuid", return_value=0, create=True), self.assertRaisesRegex(RuntimeError, "root"):
            checks.verify("linux")

    def test_windows_missing_uv_is_bootstrapped_in_temporary_environment(self):
        with patch("shutil.which", return_value=None), patch("subprocess.run") as run:
            tools = Path("temporary") / "tools"
            self.assertEqual(checks.resolve_uv(tools), checks.executable(tools, "uv"))
            self.assertEqual(run.call_args_list[0].args[0][-2:], ["venv", tools])
            self.assertEqual(run.call_args_list[1].args[0][0], checks.executable(tools, "python"))
            self.assertEqual(run.call_args_list[1].args[0][-1], f"uv=={checks.UV_VERSION}")

    def test_locked_verification_order_and_required_action_tests(self):
        secrets = {"CI_JOB_TOKEN": "job", "DISCORD_TOKEN": "bot", "BLBOT_WIN01_CANCEL_TOKEN": "selector"}
        self.enterContext(patch.dict(os.environ, {"CI_RUNNER_ID": "3", **secrets}))
        self.enterContext(patch.multiple("sys", platform="win32", version_info=(3, 14)))
        self.enterContext(patch("shutil.which", return_value="node"))
        run = Mock()
        self.enterContext(patch.multiple(
            checks, resolve_uv=Mock(return_value=Path("uv")), subprocess=Mock(spec_set=subprocess, run=run),
        ))
        self.enterContext(redirect_stdout(io.StringIO()))
        action = Path("aa_server/komodo/tests/release.test.cjs")
        with patch.object(Path, "glob", return_value=[action]):
            checks.verify("windows")
        sync, suites, lint, node = run.call_args_list
        for call in (sync, suites, lint, node):
            self.assertFalse(secrets.keys() & call.kwargs["env"].keys())
        self.assertEqual(sync.args[0][1:], ["sync", "--locked", "--extra", "dev", "--no-install-project",
                                            "--python", "3.14"])
        self.assertEqual(suites.args[0][1:], ["-m", "unittest", "discover", "-s", "tests"])
        self.assertEqual(suites.kwargs["env"]["PYTHONPATH"], "src")
        self.assertEqual(lint.args[0][0].name, "lint-imports.exe")
        self.assertEqual(node.args[0], ["node", "--test", action])
        for call in run.call_args_list:
            self.assertTrue(call.kwargs["check"])
            self.assertGreater(call.kwargs["timeout"], 0)
        with patch.object(Path, "glob", return_value=[]), self.assertRaisesRegex(RuntimeError, "Komodo"):
            checks.verify("windows")
