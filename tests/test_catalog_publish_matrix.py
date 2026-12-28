"""Executable coverage for the `matrix` job's image selection in build.yml.

GitHub keeps one pending run per concurrency group and cancels the rest, so
several merges during one long build leave only the newest run. That run must
also select the images of the merges whose runs were dropped.

The step's real shell body runs against a synthetic git repository, with stubs
for `gh` (the last successful run) and `just` (records the range it was given).
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

from test_catalog_changed_targets import HERMETIC_GIT_ENV, git

ROOT = Path(__file__).parents[1]
MATRIX_JOB = yaml.safe_load(
    (ROOT / ".github/workflows/build.yml").read_text())["jobs"]["matrix"]
STEP = next(s for s in MATRIX_JOB["steps"] if s.get("id") == "set")

GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}/gh"
[[ "${FAKE_GH_FAILS}" == "1" ]] && exit 1
printf '%s\\n' "${FAKE_PUBLISHED}"
"""
JUST_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}/just"
echo '{"oci_images":["bravo"],"printing":false,"shared_hit":false}'
"""


@unittest.skipIf(shutil.which("jq") is None, "jq is required by the step")
class PublishMatrixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.bin = Path(tmp.name) / "bin"
        self.log = Path(tmp.name) / "log"
        for path in (self.repo / "elements", self.bin, self.log):
            path.mkdir(parents=True)
        for name, body in (("gh", GH_STUB), ("just", JUST_STUB)):
            stub = self.bin / name
            stub.write_text(body)
            stub.chmod(0o755)

        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "quality@example.invalid")
        git(self.repo, "config", "user.name", "quality")
        (self.repo / "elements/targets.json").write_text(
            json.dumps({"oci_images": ["alpha", "bravo", "charlie"]}))
        self.first, self.second, self.third = (
            self.commit(name) for name in ("first", "second", "third"))

    def commit(self, name):
        (self.repo / name).write_text(name)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", name)
        return git(self.repo, "rev-parse", "HEAD").strip()

    def select(self, before="", published="", gh_fails=False, event="push", image=""):
        output = self.log / "output"
        output.write_text("")
        result = subprocess.run(
            ["bash", "-c", STEP["run"]],
            cwd=self.repo,
            capture_output=True,
            text=True,
            env={
                **HERMETIC_GIT_ENV,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.log),
                "FAKE_PUBLISHED": published,
                "FAKE_GH_FAILS": "1" if gh_fails else "0",
                "GITHUB_OUTPUT": str(output),
                "EVENT_NAME": event,
                "BEFORE": before,
                "SELECTED_IMAGE": image,
                "GH_TOKEN": "unused",
                "REPO": "example/repo",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = dict(l.split("=", 1) for l in output.read_text().splitlines())
        return json.loads(outputs["oci_images"])

    def calls(self, tool):
        path = self.log / tool
        return path.read_text().splitlines() if path.exists() else []

    def test_a_dropped_run_is_covered_by_the_next_one(self):
        # `second` was merged while `first` was building; its pending run was
        # cancelled when `third` arrived.
        self.assertEqual(self.select(before=self.second, published=self.first), ["bravo"])
        self.assertEqual(self.calls("just"), [f"changed-targets {self.first} HEAD"])

    def test_only_successful_main_push_runs_count_as_published(self):
        self.select(before=self.second, published=self.second)
        (call,) = self.calls("gh")
        for part in ("actions/workflows/build.yml/runs", "branch=main",
                     "event=push", "status=success"):
            self.assertIn(part, call)
        self.assertEqual(MATRIX_JOB["permissions"].get("actions"), "read")

    def test_without_a_usable_starting_point_every_image_is_built(self):
        everything = ["alpha", "bravo", "charlie"]
        cases = {
            "lookup failed": {"before": self.second, "gh_fails": True},
            "no successful run yet": {"before": self.second},
            "old run re-run after a newer success": {
                "before": self.first, "published": self.third},
            "unknown commit": {"before": self.second, "published": "0" * 40},
        }
        for name, kwargs in cases.items():
            with self.subTest(name):
                self.assertEqual(self.select(**kwargs), everything)
        self.assertEqual(self.calls("just"), [])

    def test_a_manual_run_does_not_look_up_earlier_runs(self):
        self.assertEqual(
            self.select(event="workflow_dispatch", image="charlie"), ["charlie"])
        self.assertEqual(self.calls("gh"), [])


if __name__ == "__main__":
    unittest.main()
