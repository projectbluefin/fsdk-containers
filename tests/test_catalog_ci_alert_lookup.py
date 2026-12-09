"""Verify ci-alert.yml delegates lookup to SHA-pinned find-alert-issue and consumes its output."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
SHARED_LOOKUP_ACTION_RE = r"^projectbluefin/actions/actions/find-alert-issue@[0-9a-f]{40}$"
TITLE_TEMPLATE = "[CI] ${{ github.event.workflow_run.name }} failed on main"
TITLE = "[CI] Build images failed on main"
FAKE_GH = r'''#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["ALERT_CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
if args[:2] in (["issue", "create"], ["issue", "reopen"], ["issue", "edit"]):
    sys.exit(0)
raise SystemExit("Unexpected gh invocation: " + repr(args))
'''


class AlertLookupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        gh = self.directory / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.calls = self.directory / "calls.jsonl"
        self.workflow = yaml.safe_load((ROOT / ".github/workflows/ci-alert.yml").read_text())
        self.steps = self.workflow["jobs"]["alert"]["steps"]
        self.env = {
            **os.environ,
            "PATH": f"{self.directory}:{os.environ['PATH']}",
            "GH_TOKEN": "fixture-only",
            "WORKFLOW": "Build images",
            "ALERT_CALLS": str(self.calls),
            "RUN_URL": "https://github.com/projectbluefin/fsdk-containers/actions/runs/123",
            "RUN_ID": "123",
            "BRANCH": "main",
            "COMMIT": "a" * 40,
            "FAILURES": "- [build](https://example.invalid/job/1) (failure)",
        }

    def run_alert_step(self, existing):
        alert = next(step for step in self.steps if step["name"] == "Create or reopen alert issue")
        self.assertEqual(alert["env"]["EXISTING"], "${{ steps.find.outputs.issue_number }}")
        shell = alert["run"].replace("${{ github.repository }}", "projectbluefin/fsdk-containers")
        env = {**self.env, "EXISTING": existing}
        result = subprocess.run(["bash", "-c", shell], env=env, text=True, capture_output=True)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []
        return result, calls

    def test_lookup_step_uses_shared_creator_filtered_action(self):
        workflow_text = (ROOT / ".github/workflows/ci-alert.yml").read_text()
        lookup = next(step for step in self.steps if step.get("id") == "find")
        self.assertEqual(lookup["name"], "Check for existing alert issue")
        self.assertRegex(lookup.get("uses", ""), SHARED_LOOKUP_ACTION_RE)
        self.assertNotIn("unpinned-uses", workflow_text)
        self.assertRegex(
            workflow_text,
            r"uses:\s+projectbluefin/actions/actions/find-alert-issue@[0-9a-f]{40}\s+#\s*v1\s+#\s*zizmor:\s*ignore\[ref-version-mismatch\]",
        )
        self.assertNotIn("run", lookup)
        self.assertEqual(lookup.get("with"), {"title": TITLE_TEMPLATE})
        alert = next(step for step in self.steps if step["name"] == "Create or reopen alert issue")
        self.assertIn('--title "[CI] ${WORKFLOW} failed on main"', alert["run"])
        self.assertEqual(alert["env"]["EXISTING"], "${{ steps.find.outputs.issue_number }}")

    def test_matched_alert_is_reopened_and_relabeled(self):
        result, calls = self.run_alert_step("336")
        self.assertEqual(result.returncode, 0, result.stderr)
        mutations = [call for call in calls if call[0] == "issue"]
        self.assertEqual([call[:3] for call in mutations], [["issue", "reopen", "336"], ["issue", "edit", "336"]])
        self.assertIn("--add-label", mutations[1])

    def test_empty_lookup_output_creates_alert_with_exact_title(self):
        result, calls = self.run_alert_step("")
        self.assertEqual(result.returncode, 0, result.stderr)
        mutations = [call for call in calls if call[0] == "issue"]
        self.assertEqual(len(mutations), 1)
        self.assertEqual(mutations[0][:2], ["issue", "create"])
        self.assertEqual(mutations[0][mutations[0].index("--title") + 1], TITLE)

    def test_each_publisher_gets_its_own_alert(self):
        # PyYAML reads the `on:` key as the boolean True.
        watched = self.workflow[True]["workflow_run"]["workflows"]
        lookup = next(step for step in self.steps if step.get("id") == "find")
        for name in ("printing-base.yml", "printing-runtime-layer.yml"):
            publisher = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())["name"]
            self.assertIn(publisher, watched)
        self.assertIn("github.event.workflow_run.event == 'schedule'", self.workflow["jobs"]["alert"]["if"])
        self.env["WORKFLOW"] = "Printing base bundle"
        expected_title = lookup["with"]["title"].replace("${{ github.event.workflow_run.name }}", "Printing base bundle")
        result, calls = self.run_alert_step("")
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(call for call in calls if call[:2] == ["issue", "create"])
        self.assertEqual(create[create.index("--title") + 1], expected_title)


if __name__ == "__main__":
    unittest.main()
