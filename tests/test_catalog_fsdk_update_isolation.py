"""auto-update-fsdk.yml must keep the Mergeraptor key away from BuildStream.

A job's runner can hold every secret the job names, whatever step names it, so
the job that runs BuildStream must name none, and the job that holds the key
must accept only a well-formed junction ref (#765).
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "auto-update-fsdk.yml"
JUNCTION = "elements/freedesktop-sdk.bst"
NEW_REF = "freedesktop-sdk-99.08.1-0-g" + "a" * 40


def _jobs():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def _step(job, name):
    (step,) = [s for s in _jobs()[job]["steps"] if s.get("name") == name]
    return step


class JobIsolation(unittest.TestCase):
    def test_only_push_names_secrets(self):
        workflow = yaml.safe_load(WORKFLOW.read_text())
        jobs = workflow.pop("jobs")
        # A workflow-level `env:` reaches every job, `track` included.
        self.assertNotIn("secrets", yaml.dump(workflow))
        # Any spelling: secrets.X, secrets['X'], toJSON(secrets).
        holders = {n for n, job in jobs.items() if "secrets" in yaml.dump(job)}
        self.assertEqual(holders, {"push"})

    def test_only_track_runs_buildstream(self):
        runners = {
            name
            for name, job in _jobs().items()
            if any(
                line.strip().startswith(("just ", "bst "))
                for step in job["steps"]
                for line in step.get("run", "").splitlines()
            )
        }
        self.assertEqual(runners, {"track"})

    def test_ref_is_checked_before_the_token_exists(self):
        names = [s.get("name") for s in _jobs()["push"]["steps"]]
        self.assertLess(
            names.index("Apply new ref"), names.index("Get mergeraptor token")
        )


class WorkflowShell(unittest.TestCase):
    """Run the workflow's own shell against a throwaway copy of the junction."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.output = Path(tmp.name) / "output"
        self.output.touch()
        (self.repo / "elements").mkdir(parents=True)
        self.junction = self.repo / JUNCTION
        shutil.copy(ROOT / JUNCTION, self.junction)
        self.original = self.junction.read_text()
        self.git("init", "-q")
        self.git("add", "-A")
        self.git(
            "-c", "user.name=t", "-c", "user.email=t@example.com",
            "-c", "commit.gpgsign=false", "commit", "-qm", "base",
        )

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def run_step(self, job, name, **env):
        return subprocess.run(
            ["bash", "-e", "-c", _step(job, name)["run"]],
            cwd=self.repo,
            env={**os.environ, "GITHUB_OUTPUT": str(self.output), **env},
            capture_output=True,
            text=True,
        )

    def bumped(self):
        return "".join(
            f"  ref: {NEW_REF}\n" if line.startswith("  ref: ") else line
            for line in self.original.splitlines(keepends=True)
        )


class RefHandoff(WorkflowShell):
    def test_track_reports_no_change(self):
        result = self.run_step("track", "Check for updates")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(), "changes=false\n")

    def test_new_ref_survives_the_handoff(self):
        self.junction.write_text(self.bumped())
        result = self.run_step("track", "Check for updates")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(), f"changes=true\nref={NEW_REF}\n")

        self.git("reset", "-q", "--hard")
        result = self.run_step("push", "Apply new ref", REF=NEW_REF)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.junction.read_text(), self.bumped())

    def test_track_refuses_edits_beyond_the_ref(self):
        self.junction.write_text(self.bumped() + "# extra\n")
        result = self.run_step("track", "Check for updates")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("more than the junction ref", result.stderr)

    def test_push_accepts_the_ref_formats_upstream_has_used(self):
        for release in ("26.08.6", "26.08beta.3", "26.08rc.1"):
            with self.subTest(release=release):
                self.git("reset", "-q", "--hard")
                ref = f"freedesktop-sdk-{release}-0-g{'b' * 40}"
                result = self.run_step("push", "Apply new ref", REF=ref)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_push_refuses_malformed_refs(self):
        for ref in (
            "",
            "main",
            NEW_REF[:-1],
            NEW_REF + "/;s/junction/evil/",
            NEW_REF + "\nevil: true",
            "evil: true\n" + NEW_REF,
        ):
            with self.subTest(ref=ref):
                result = self.run_step("push", "Apply new ref", REF=ref)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not a freedesktop-sdk ref", result.stderr)
                self.assertEqual(self.junction.read_text(), self.original)


GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
case "$*" in
  "pr list "*) printf '%s\\n' "${FAKE_PR}" ;;
  *"/contents/"*) [[ -n "${FAKE_OPEN_REF}" ]] || exit 1
                  printf 'sources:\\n  ref: %s\\n' "${FAKE_OPEN_REF}" ;;
  *"/dispatches "*) exit "${FAKE_DISPATCH_STATUS}" ;;
esac
"""
PUSH_STUB = """#!/usr/bin/env bash
printf 'push %s\\n' "$*" >> "${STUB_LOG}"
"""


class OpenBumpPullRequest(WorkflowShell):
    """The nightly run must not push the same bump over an open PR."""

    OLD_REF = "freedesktop-sdk-99.08.0-0-g" + "c" * 40

    def setUp(self):
        super().setUp()
        self.log = self.repo.parent / "calls"
        bin_dir = self.repo.parent / "bin"
        bin_dir.mkdir()
        (self.repo / "scripts").mkdir()
        for path, body in (
            (bin_dir / "gh", GH_STUB),
            (self.repo / "scripts" / "git-push-token.sh", PUSH_STUB),
        ):
            path.write_text(body)
            path.chmod(0o755)
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        self.junction.write_text(self.bumped())

    def publish(self, pr="", open_ref="", event="schedule", attempt="1",
                dispatch_status=0):
        self.log.write_text("")
        result = self.run_step(
            "push", "Create PR and Trigger Dispatch",
            PATH=self.path, STUB_LOG=str(self.log), FAKE_PR=pr,
            FAKE_OPEN_REF=open_ref, GH_TOKEN="unused",
            REPOSITORY="example/repo", REF=NEW_REF,
            GITHUB_EVENT_NAME=event, GITHUB_RUN_ATTEMPT=attempt,
            FAKE_DISPATCH_STATUS=str(dispatch_status),
        )
        self.assertEqual(result.returncode, dispatch_status, result.stderr)
        calls = self.log.read_text()
        return {
            "push": "push example/repo auto/update-fsdk --force" in calls,
            "create": "pr create " in calls,
            "dispatch": "repos/example/repo/dispatches" in calls,
        }

    def test_the_same_ref_is_not_pushed_again(self):
        self.assertEqual(
            self.publish(pr="12", open_ref=NEW_REF),
            {"push": False, "create": False, "dispatch": False},
        )

    def test_a_failed_dispatch_is_sent_again_without_a_push(self):
        self.assertEqual(
            self.publish(dispatch_status=1),
            {"push": True, "create": True, "dispatch": True},
        )
        for event, attempt in (("schedule", "2"), ("workflow_dispatch", "1")):
            with self.subTest(event=event, attempt=attempt):
                self.assertEqual(
                    self.publish(pr="12", open_ref=NEW_REF,
                                 event=event, attempt=attempt),
                    {"push": False, "create": False, "dispatch": True},
                )

    def test_a_newer_ref_replaces_the_one_in_the_open_pr(self):
        self.assertEqual(
            self.publish(pr="12", open_ref=self.OLD_REF),
            {"push": True, "create": False, "dispatch": True},
        )

    def test_an_unreadable_branch_is_pushed(self):
        self.assertEqual(
            self.publish(pr="12"),
            {"push": True, "create": False, "dispatch": True},
        )

    def test_a_leftover_branch_without_a_pr_is_pushed(self):
        self.assertEqual(
            self.publish(open_ref=NEW_REF),
            {"push": True, "create": True, "dispatch": True},
        )


if __name__ == "__main__":
    unittest.main()
