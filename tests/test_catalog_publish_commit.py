"""One publish run builds, describes and signs one commit (#806)."""

from pathlib import Path
import os
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
PINNED_REF = "${{ github.event.client_payload.ref || github.sha }}"


def checkout_refs(job):
    return [step.get("with", {}).get("ref") for step in job["steps"]
            if step.get("uses", "").startswith("actions/checkout@")]


class PublishCommitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = yaml.safe_load((WORKFLOWS / "build.yml").read_text())
        cls.oci = yaml.safe_load((WORKFLOWS / "oci-images.yml").read_text())
        cls.guard = next(
            step for step in cls.oci["jobs"]["manifest"]["steps"]
            if step.get("name") == "Refuse to publish a superseded commit on re-run")

    def test_every_publish_job_checks_out_the_run_commit(self):
        self.assertEqual(checkout_refs(self.build["jobs"]["matrix"]), [PINNED_REF])
        self.assertEqual(self.build["jobs"]["oci-images"]["with"]["ref"], PINNED_REF)
        for name, job in self.oci["jobs"].items():
            with self.subTest(job=name):
                self.assertEqual(checkout_refs(job), ["${{ inputs.ref }}"])

    def test_publication_stays_serialized_across_commits(self):
        self.assertEqual(
            self.oci["concurrency"]["group"],
            "oci-image-${{ github.event.client_payload.ref || github.ref }}-${{ inputs.image }}")

    def run_guard(self, tip):
        """Run the guard step with a stub `gh` that reports `tip` as main."""
        with tempfile.TemporaryDirectory() as tmp:
            gh = Path(tmp) / "gh"
            gh.write_text("#!/bin/sh\nexit 1\n" if tip is None else f"#!/bin/sh\necho {tip}\n")
            gh.chmod(0o755)
            env = {"PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                   "REPO": "o/r", "COMMIT": "a" * 40}
            return subprocess.run(["bash", "-c", self.guard["run"]], env=env,
                                  capture_output=True).returncode

    def test_rerun_publishes_only_the_tip_of_main(self):
        self.assertEqual(self.guard["if"], "github.run_attempt > 1")
        self.assertEqual(self.run_guard("a" * 40), 0)
        self.assertNotEqual(self.run_guard("b" * 40), 0)
        self.assertNotEqual(self.run_guard(None), 0)


if __name__ == "__main__":
    unittest.main()
