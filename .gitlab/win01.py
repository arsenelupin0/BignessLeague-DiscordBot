"""Offer verification to WIN01. Only a confirmed withdrawal permits Linux fallback."""

import http.client
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PROJECT = 3
WIN01 = 3
GRACE_SECONDS = 15
SETTLE_SECONDS = 8
DECISION = Path(".win01-decision.json")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def gitlab(endpoint: str, *, cancel: bool = False):
    headers = {"Accept": "application/json", "Cache-Control": "no-cache", "User-Agent": "BLbot-CI/1.0"}
    if cancel:
        require(bool(re.fullmatch(r"jobs/[1-9][0-9]*/cancel", endpoint)), "Invalid cancellation target.")
        token = os.environ.get("BLBOT_WIN01_CANCEL_TOKEN")
        if not token:
            raise RuntimeError("Missing BLBOT_WIN01_CANCEL_TOKEN in ci/runner-selection.")
        headers["PRIVATE-TOKEN"] = token
    # Public metadata needs no credentials. Never forward the cancellation token to a redirect.
    connection = http.client.HTTPSConnection("gitlab.peakswinds.com", timeout=6)
    try:
        connection.request("POST" if cancel else "GET", f"/api/v4/projects/{PROJECT}/{endpoint}", headers=headers)
        response = connection.getresponse()
        require(200 <= response.status < 300, f"GitLab HTTP {response.status} for {endpoint}.")
        return json.load(response)
    except (OSError, ValueError, http.client.HTTPException):
        raise RuntimeError(f"GitLab request failed for {endpoint}.") from None
    finally:
        connection.close()


def positive_id(value) -> int:
    require(type(value) is int and value > 0, "Invalid GitLab identifier.")
    return value


@dataclass(frozen=True)
class Parent:
    id: int
    ref: str
    sha: str

    @classmethod
    def current(cls):
        env = os.environ
        require(env["CI_PROJECT_ID"] == str(PROJECT) and env["CI_RUNNER_ID"] == "1"
                and env["CI_COMMIT_REF_PROTECTED"] == "true" and env["CI_COMMIT_BRANCH"] in {"develop", "master"}
                and env["CI_PIPELINE_SOURCE"] in {"push", "web"}
                and bool(re.fullmatch(r"[1-9][0-9]*", env["CI_PIPELINE_ID"]))
                and bool(re.fullmatch(r"[a-f0-9]{40}", env["CI_COMMIT_SHA"])),
                "Expected a protected BLbot parent pipeline on pkserver.")
        return cls(int(env["CI_PIPELINE_ID"]), env["CI_COMMIT_BRANCH"], env["CI_COMMIT_SHA"])

    def matches(self, pipeline: dict) -> bool:
        return (pipeline["ref"] == self.ref and pipeline["sha"] == self.sha
                and pipeline.get("project_id", PROJECT) == PROJECT)

    def child_id(self) -> int:
        triggers = gitlab(f"pipelines/{self.id}/trigger_jobs")
        offers = [trigger for trigger in triggers if trigger["name"] == "offer_win01"]
        require(len(offers) == 1, "Expected exactly one WIN01 offer.")
        offer = offers[0]
        parent, child = offer["pipeline"], offer["downstream_pipeline"]
        require(offer["status"] == "success" and parent["id"] == self.id and self.matches(parent)
                and self.matches(child) and child["id"] != self.id, "Unexpected WIN01 trigger.")
        return positive_id(child["id"])

    def job(self, child: int, expected_id: int | None = None) -> dict:
        jobs = gitlab(f"pipelines/{child}/jobs?include_retried=true")
        require(len(jobs) == 1, "Expected a single WIN01 verification job without retries.")
        job = jobs[0]
        pipeline = job["pipeline"]
        job_id = positive_id(job["id"])
        require(job["name"] == "verify_win01" and (expected_id is None or expected_id == job_id)
                and pipeline["id"] == child and pipeline["project_id"] == PROJECT
                and pipeline["source"] == "parent_pipeline" and self.matches(pipeline)
                and job["commit"]["id"] == self.sha, "Unexpected WIN01 job or checkout.")
        return job


def unclaimed(job: dict) -> bool:
    return job["runner"] is None and job["started_at"] is None and job.get("runner_manager") is None


def assigned_to_windows(job: dict) -> bool:
    return (job["runner"] or {}).get("id") == WIN01


def select(parent: Parent, child: int, job: dict) -> str:
    job_id = job["id"]
    # GitLab may still be allocating the per-pipeline resource group.
    deadline = time.monotonic() + SETTLE_SECONDS
    while job["status"] in {"created", "waiting_for_resource"} and time.monotonic() < deadline:
        time.sleep(1)
        job = parent.job(child, job_id)
    deadline = time.monotonic() + GRACE_SECONDS
    while job["status"] == "pending" and unclaimed(job) and time.monotonic() < deadline:
        time.sleep(1)
        job = parent.job(child, job_id)
    if job["status"] == "pending" and unclaimed(job):
        job = parent.job(child, job_id)
    # If the runner has just taken the job, wait for the assignment instead of canceling.
    deadline = time.monotonic() + SETTLE_SECONDS
    while job["status"] == "preparing" or (job["status"] == "pending" and not unclaimed(job)):
        require(time.monotonic() < deadline, "WIN01 assignment did not settle.")
        time.sleep(1)
        job = parent.job(child, job_id)
        require(not unclaimed(job), "WIN01 assignment changed unexpectedly.")
    if job["status"] in {"running", "success"} and assigned_to_windows(job):
        return "windows"

    require(job["status"] == "pending" and unclaimed(job), "WIN01 did not leave an unclaimed pending job.")
    canceled = gitlab(f"jobs/{job_id}/cancel", cancel=True)
    require(canceled["id"] == job_id and canceled["status"] == "canceled" and unclaimed(canceled),
            "WIN01 cancellation was not confirmed or raced a runner.")
    final = parent.job(child, job_id)
    require(final["status"] == "canceled" and unclaimed(final), "WIN01 job changed during cancellation.")
    return "linux"


def verify(parent: Parent, child: int, job: dict, runner: str) -> None:
    if runner == "linux":
        require(job["status"] == "canceled" and unclaimed(job), "WIN01 withdrawal is no longer valid.")
        return
    # The shared resource group should already have been released by the Windows job.
    deadline = time.monotonic() + SETTLE_SECONDS
    while assigned_to_windows(job) and job["status"] == "running" and time.monotonic() < deadline:
        time.sleep(1)
        job = parent.job(child, job["id"])
    require(runner == "windows" and assigned_to_windows(job) and job["status"] == "success",
            "WIN01 verification did not succeed. Linux will not repeat the tests.")


def main(command: str) -> None:
    require(command in {"select", "verify"}, "Expected select or verify.")
    try:
        parent = Parent.current()
        child = parent.child_id()
        job = parent.job(child)
        identity = {"parent": parent.id, "sha": parent.sha, "child": child, "job": job["id"]}
        if command == "select":
            require(os.environ["CI_ENVIRONMENT_NAME"] == "ci/runner-selection", "Wrong runner selection scope.")
            runner = select(parent, child, job)
            DECISION.write_text(json.dumps({**identity, "runner": runner}), encoding="utf-8")
        else:
            decision = json.loads(DECISION.read_text(encoding="utf-8"))
            runner = decision.pop("runner")
            require(decision == identity, "WIN01 decision does not belong to this pipeline and job.")
            verify(parent, child, job, runner)
            print(runner)
        print(f"Child pipeline #{child}, job #{job['id']}, BLbot tests on {runner}.", file=sys.stderr)
    except (KeyError, TypeError, ValueError, AttributeError, OSError):
        raise RuntimeError("Missing or invalid CI configuration, GitLab response or runner decision.") from None


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else "")
    except RuntimeError as error:
        sys.exit(str(error))
