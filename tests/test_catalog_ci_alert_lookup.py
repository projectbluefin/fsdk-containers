"""Check the alert lookup wiring and the create step against a fake gh, never GitHub."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
TITLE = "[CI] Build images failed on main"
FAKE_GH = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
fixture = json.loads(Path(os.environ["ALERT_FIXTURE"]).read_text())
with open(os.environ["ALERT_CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
if args[0] == "api":
    if "--slurp" in args and ("--jq" in args or "--template" in args):
        raise SystemExit("the --slurp option is not supported with --jq or --template")
    if fixture.get("api_error"):
        if fixture["api_error"] == "partial":
            print(json.dumps([[{"number": 336, "title": "[CI] Build images failed on main", "state": "closed"}]]))
        sys.exit(1)
    endpoint = next(arg for arg in args if arg.startswith("repos/"))
    assert endpoint.startswith("repos/projectbluefin/fsdk-containers/issues?")
    pages = fixture["pages"]
    if "state=all" not in endpoint:
        pages = [[issue for issue in page if issue["state"] == "open"] for page in pages]
    if "--paginate" not in args:
        pages = pages[:1]
    data = pages if "--slurp" in args else pages[0]
    print(json.dumps(data))
    sys.exit(0)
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
        self.fixture = self.directory / "fixture.json"
        self.output = self.directory / "output"
        self.steps = yaml.safe_load((ROOT / ".github/workflows/ci-alert.yml").read_text())["jobs"]["alert"]["steps"]
        self.env = {
            **os.environ,
            "PATH": f"{self.directory}:{os.environ['PATH']}",
            "GH_TOKEN": "fixture-only",
            "WORKFLOW": "Build images",
            "ALERT_FIXTURE": str(self.fixture),
            "ALERT_CALLS": str(self.calls),
            "GITHUB_OUTPUT": str(self.output),
            "RUN_URL": "https://github.com/projectbluefin/fsdk-containers/actions/runs/123",
            "RUN_ID": "123", "BRANCH": "main", "COMMIT": "a" * 40,
            "FAILURES": "- [build](https://example.invalid/job/1) (failure)",
        }

    def exercise(self, existing=""):
        """Run the create step as the workflow would after the shared lookup chose `existing`."""
        self.fixture.write_text(json.dumps({"pages": [[]], "api_error": False}))
        self.env["EXISTING"] = existing
        alert = next(step for step in self.steps if step["name"] == "Create or reopen alert issue")
        result = self.run_step(alert)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []
        return result, calls

    def run_step(self, step):
        shell = step["run"].replace("${{ github.repository }}", "projectbluefin/fsdk-containers")
        return subprocess.run(["bash", "-c", shell], env=self.env, text=True, capture_output=True)

    def test_lookup_uses_the_shared_action_with_the_title_the_create_step_uses(self):
        # The lookup itself (exact title, creator filter, refusal on two matches) is
        # tested in projectbluefin/actions; here we pin the wiring.
        lookup = next(step for step in self.steps if step.get("id") == "find")
        self.assertRegex(
            lookup["uses"],
            r"^projectbluefin/actions/actions/find-alert-issue@[0-9a-f]{40}$",
        )
        self.assertNotIn("run", lookup)
        self.assertEqual(lookup["with"], {"title": "[CI] ${{ github.event.workflow_run.name }} failed on main"})
        alert = next(step for step in self.steps if step["name"] == "Create or reopen alert issue")
        self.assertIn('--title "[CI] ${WORKFLOW} failed on main"', alert["run"])
        self.assertEqual(alert["env"]["EXISTING"], "${{ steps.find.outputs.issue_number }}")

    def test_found_alert_is_reopened_not_duplicated(self):
        result, calls = self.exercise("336")
        self.assertEqual(result.returncode, 0, result.stderr)
        mutations = [call for call in calls if call[0] == "issue"]
        self.assertEqual([call[:3] for call in mutations], [["issue", "reopen", "336"], ["issue", "edit", "336"]])
        self.assertIn("--add-label", mutations[1])

    def test_no_found_alert_creates_one_with_the_expected_title(self):
        result, calls = self.exercise("")
        self.assertEqual(result.returncode, 0, result.stderr)
        mutations = [call for call in calls if call[0] == "issue"]
        self.assertEqual(len(mutations), 1)
        self.assertEqual(mutations[0][:2], ["issue", "create"])
        self.assertEqual(mutations[0][mutations[0].index("--title") + 1], TITLE)

    def test_each_publisher_gets_its_own_alert(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/ci-alert.yml").read_text())
        # PyYAML reads the `on:` key as the boolean True.
        watched = workflow[True]["workflow_run"]["workflows"]
        for name in ("printing-base.yml", "printing-runtime-layer.yml", "vulnerability-scan.yml",
                     "ghcr-cleanup.yml", "auto-update-fsdk.yml", "brew-nspawn.yml"):
            publisher = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())["name"]
            self.assertIn(publisher, watched)
        self.assertIn("github.event.workflow_run.event == 'schedule'", workflow["jobs"]["alert"]["if"])
        self.env["WORKFLOW"] = "Printing base bundle"
        result, calls = self.exercise("")
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(call for call in calls if call[:2] == ["issue", "create"])
        self.assertEqual(create[create.index("--title") + 1], "[CI] Printing base bundle failed on main")


if __name__ == "__main__":
    unittest.main()
