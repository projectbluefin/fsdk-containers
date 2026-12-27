"""refresh-bst-refs.yml must keep the Mergeraptor key away from PR code.

A job's runner can hold every secret the job names, whatever step names it, so
the job that runs PR-controlled code must name none, and the job that holds the
key must run nothing from the PR branch and accept only element edits (#762).
"""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "refresh-bst-refs.yml"
APPLY_STEP = "Apply refreshed refs"


def _jobs():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def _runs(job):
    return "\n".join(step.get("run", "") for step in job["steps"])


class JobIsolation(unittest.TestCase):
    def test_only_push_names_the_app_secrets(self):
        holders = {n for n, job in _jobs().items() if "MERGERAPTOR" in yaml.dump(job)}
        self.assertEqual(holders, {"push"})

    def test_job_running_pr_code_names_no_secret(self):
        track = _jobs()["track"]
        self.assertIn("just validate", _runs(track))
        # Any spelling: secrets.X, secrets['X'], toJSON(secrets).
        self.assertNotRegex(yaml.dump(track), r"\bsecrets\b")
        # Workflow-level env reaches every job, this one included.
        self.assertNotIn("env", yaml.safe_load(WORKFLOW.read_text()))
        self.assertEqual(track["permissions"], {"contents": "read"})

    def test_only_track_runs_repository_code(self):
        for name, job in _jobs().items():
            if name == "track":
                continue
            with self.subTest(job=name):
                self.assertNotRegex(_runs(job), r"\bjust\b|\bpython3?\b|scripts/")
                for step in job["steps"]:
                    self.assertFalse(step.get("uses", "").startswith("./"))

    def test_checkouts_pin_the_resolved_commit_without_credentials(self):
        for name in ("track", "push"):
            with self.subTest(job=name):
                (checkout,) = [
                    s
                    for s in _jobs()[name]["steps"]
                    if s.get("uses", "").startswith("actions/checkout@")
                ]
                self.assertEqual(
                    checkout["with"]["ref"], "${{ needs.resolve.outputs.head_sha }}"
                )
                self.assertIs(checkout["with"]["persist-credentials"], False)

    def test_patch_is_checked_before_the_token_exists(self):
        names = [s.get("name") for s in _jobs()["push"]["steps"]]
        self.assertLess(names.index(APPLY_STEP), names.index("Get mergeraptor token"))


class PatchGate(unittest.TestCase):
    """Run the push job's own shell against patches from a throwaway repo."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.patch = Path(tmp.name) / "refs.patch"
        (self.repo / "elements" / "oci").mkdir(parents=True)
        for path in ("elements/top.bst", "elements/oci/a.bst", "Justfile"):
            (self.repo / path).write_text("ref: old\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git(
            "-c", "user.name=t", "-c", "user.email=t@example.com",
            "-c", "commit.gpgsign=false", "commit", "-qm", "base",
        )

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True
        ).stdout

    def gate(self):
        """Turn the working tree into a patch, reset, and run the step on it."""
        self.git("add", "-A")
        self.patch.write_bytes(self.git("diff", "--cached", "--binary"))
        self.git("reset", "-q", "--hard")
        (step,) = [
            s for s in _jobs()["push"]["steps"] if s.get("name") == APPLY_STEP
        ]
        return subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            cwd=self.repo,
            env={**os.environ, "PATCH": str(self.patch)},
            capture_output=True,
            text=True,
        )

    def test_accepts_edits_to_existing_elements(self):
        (self.repo / "elements/top.bst").write_text("ref: new\n")
        (self.repo / "elements/oci/a.bst").write_text("ref: new\n")
        result = self.gate()
        self.assertEqual(result.returncode, 0, result.stderr)

    def assert_refused(self):
        result = self.gate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("changes more than element files", result.stderr)

    def test_refuses_other_file_alongside_an_element(self):
        (self.repo / "elements/top.bst").write_text("ref: new\n")
        (self.repo / "Justfile").write_text("evil\n")
        self.assert_refused()

    def test_refuses_new_element(self):
        (self.repo / "elements/new.bst").write_text("ref: new\n")
        self.assert_refused()

    def test_refuses_deleted_element(self):
        (self.repo / "elements/top.bst").unlink()
        self.assert_refused()

    def test_refuses_element_replaced_by_symlink(self):
        (self.repo / "elements/top.bst").unlink()
        (self.repo / "elements/top.bst").symlink_to("/etc/passwd")
        self.assert_refused()


if __name__ == "__main__":
    unittest.main()
