"""Run CI alert workflow shell branches against local API fixtures only."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
TITLE = "[CI] Build images failed on main"
RUN_URL = "https://github.com/projectbluefin/fsdk-containers/actions/runs/123"
FAKE_GH = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys

args = sys.argv[1:]
f = json.loads(Path(os.environ["ALERT_FIXTURE"]).read_text())
with open(os.environ["ALERT_CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
if args[0] == "api":
    if "--slurp" in args and ("--jq" in args or "--template" in args):
        raise SystemExit("the --slurp option is not supported with --jq or --template")
    endpoint = next(arg for arg in args if arg.startswith("repos/"))
    if endpoint.endswith("/commits/main"):
        if f.get("commit_error"):
            sys.exit(1)
        data = {"sha": f["main_sha"]}
    elif endpoint.startswith("repos/projectbluefin/fsdk-containers/actions/runs/123/jobs?"):
        if f.get("jobs_error"):
            sys.exit(1)
        data = [{"jobs": page} for page in f.get("job_pages", [f["jobs"]])]
    elif endpoint.startswith("repos/projectbluefin/fsdk-containers/issues?"):
        data = [f["issues"]] if "--slurp" in args else f["issues"]
    else:
        raise SystemExit("Unexpected API endpoint: " + endpoint)
elif args[:2] == ["issue", "list"]:
    data = f["issues"]
elif args[:2] == ["issue", "view"]:
    if f.get("state_error"):
        sys.exit(1)
    data = {"state": f["issue_state"]}
else:
    assert args[:2] in (["issue", "create"], ["issue", "reopen"], ["issue", "edit"], ["issue", "close"]), args
    sys.exit(0)
if "--jq" not in args:
    print(json.dumps(data))
    sys.exit(0)
result = subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=json.dumps(data), text=True, capture_output=True)
sys.stdout.write(result.stdout)
sys.stderr.write(result.stderr)
sys.exit(result.returncode)
'''


@unittest.skipIf(shutil.which("jq") is None, "jq is required for API fixture filtering")
class AlertRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        gh = self.directory / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.calls = self.directory / "calls.jsonl"
        self.fixture = self.directory / "fixture.json"
        self.workflow = yaml.safe_load((ROOT / ".github/workflows/ci-alert.yml").read_text())["jobs"]["alert"]
        self.event = {"name": "Build images", "event": "push", "head_branch": "main", "conclusion": "success", "head_sha": "a" * 40, "html_url": RUN_URL, "id": "123"}
        self.data = {
            "main_sha": "a" * 40, "issue_state": "OPEN",
            "issues": [{"number": 336, "title": TITLE, "state": "open", "user": {"login": "github-actions[bot]"}}],
            "jobs": [{"name": conclusion + " job", "html_url": f"https://example.invalid/jobs/{index}", "conclusion": conclusion}
                     for index, conclusion in enumerate(("failure", "cancelled", "timed_out", "skipped", "success"))],
        }
        self.outputs = {}

    def resolve(self, expression):
        if expression == "github.repository":
            return "projectbluefin/fsdk-containers"
        if expression == "secrets.GITHUB_TOKEN":
            return "fixture-only"
        if expression.startswith("github.event.workflow_run."):
            return self.event.get(expression.rsplit(".", 1)[1], "")
        match = re.fullmatch(r"steps\.(\w+)\.outputs\.(\w+)", expression)
        if match:
            return self.outputs.get(match[1], {}).get(match[2], "")
        raise AssertionError("Unknown workflow expression: " + expression)

    def render(self, text):
        return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", lambda match: self.resolve(match[1]), text)

    def enabled(self, condition):
        condition = re.sub(r"github\.event\.workflow_run\.\w+|steps\.\w+\.outputs\.\w+", lambda match: repr(self.resolve(match[0])), condition)
        return eval(condition.replace("&&", " and ").replace("||", " or "), {"__builtins__": {}})

    def find_alert_issue(self, step):
        """Stand in for projectbluefin/actions find-alert-issue, which is tested in its own repository."""
        self.assertRegex(
            step["uses"],
            r"^projectbluefin/actions/actions/find-alert-issue@[0-9a-f]{40}$",
            step["uses"],
        )
        title = self.render(step["with"]["title"])
        author = step["with"].get("author", "github-actions[bot]")
        matches = [issue["number"] for issue in self.data["issues"]
                   if issue["title"] == title and issue.get("user", {}).get("login") == author]
        if len(matches) > 1:
            return 1, {}
        return 0, {"issue_number": str(matches[0]) if matches else ""}

    def exercise(self):
        self.fixture.write_text(json.dumps(self.data))
        if not self.enabled(self.workflow["if"]):
            return 0, []
        returncode = 0
        for index, step in enumerate(self.workflow["steps"]):
            if not self.enabled(step.get("if", "True")):
                continue
            if "uses" in step:
                returncode, outputs = self.find_alert_issue(step)
                if returncode:
                    break
                self.outputs[step["id"]] = outputs
                continue
            output = self.directory / f"output-{index}"
            env = {
                **os.environ,
                "PATH": f"{self.directory}:{os.environ['PATH']}",
                "ALERT_FIXTURE": str(self.fixture), "ALERT_CALLS": str(self.calls),
                "GITHUB_OUTPUT": str(output),
                **{key: self.render(value) for key, value in self.workflow.get("env", {}).items()},
                **{key: self.render(value) for key, value in step.get("env", {}).items()},
            }
            result = subprocess.run(["bash", "-c", self.render(step["run"])], env=env, text=True, capture_output=True)
            returncode = result.returncode
            if returncode:
                break
            if step.get("id") and output.exists():
                values = {}
                lines = iter(output.read_text().splitlines())
                for line in lines:
                    if "<<" in line:
                        key, delimiter = line.split("<<", 1)
                        body = []
                        for line in lines:
                            if line == delimiter:
                                break
                            body.append(line)
                        values[key] = "\n".join(body)
                    else:
                        key, value = line.split("=", 1)
                        values[key] = value
                self.outputs[step["id"]] = values
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []
        return returncode, calls

    def test_current_green_closes_open_alert_with_actual_run_link(self):
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        closes = [call for call in calls if call[:2] == ["issue", "close"]]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0][2], "336")
        self.assertEqual(closes[0][-1], f"Build images is green on main again: {RUN_URL}")

    def test_repeated_green_does_not_comment_again(self):
        self.data["issue_state"] = "CLOSED"
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertFalse(any(call[:2] == ["issue", "close"] for call in calls))

    def test_stale_green_never_closes_newer_alert(self):
        self.data["main_sha"] = "b" * 40
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertFalse(any(call[:2] in (["issue", "view"], ["issue", "close"]) for call in calls))

    def test_failed_main_lookup_does_not_close_alert(self):
        self.data["commit_error"] = True
        code, calls = self.exercise()
        self.assertNotEqual(code, 0)
        self.assertFalse(any(call[:2] == ["issue", "close"] for call in calls))

    def test_failed_state_lookup_does_not_close_alert(self):
        self.data["state_error"] = True
        code, calls = self.exercise()
        self.assertNotEqual(code, 0)
        self.assertFalse(any(call[:2] == ["issue", "close"] for call in calls))

    def test_failure_reopens_alert_and_reports_root_cause_jobs(self):
        self.event["conclusion"] = "failure"
        self.data["issue_state"] = "CLOSED"
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertEqual([call[:3] for call in calls if call[:2] == ["issue", "reopen"]], [["issue", "reopen", "336"]])
        edit = next(call for call in calls if call[:2] == ["issue", "edit"])
        body = edit[edit.index("--body") + 1]
        for conclusion in ("failure", "cancelled", "timed_out"):
            self.assertIn(f"({conclusion})", body)
        for conclusion in ("skipped", "success"):
            self.assertNotIn(f"({conclusion})", body)
        self.assertIn(RUN_URL, body)
        self.assertFalse(any(call[:2] in (["issue", "create"], ["issue", "close"]) for call in calls))

    def test_failure_creates_alert_only_when_no_existing_issue(self):
        self.event["conclusion"] = "failure"
        self.data["issues"] = []
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertEqual(len([call for call in calls if call[:2] == ["issue", "create"]]), 1)
        self.assertFalse(any(call[:2] == ["issue", "close"] for call in calls))

    def test_cancelled_without_jobs_does_not_mutate_alert(self):
        self.event["conclusion"] = "cancelled"
        self.data["jobs"] = []
        for issues in ([], [{"number": 336, "title": TITLE, "state": "closed", "user": {"login": "github-actions[bot]"}}]):
            with self.subTest(issues=issues):
                self.data["issues"] = issues
                code, calls = self.exercise()
                self.assertEqual(code, 0)
                self.assertFalse(any(call[:2] in (["issue", "create"], ["issue", "reopen"], ["issue", "edit"]) for call in calls))

    def test_outsider_same_titled_issue_is_ignored_by_lookup(self):
        self.event["conclusion"] = "failure"
        self.data["issue_state"] = "CLOSED"
        self.data["issues"] = [
            {"number": 999, "title": TITLE, "state": "open", "user": {"login": "outsider"}},
            {"number": 336, "title": TITLE, "state": "closed", "user": {"login": "github-actions[bot]"}},
        ]
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertEqual([call[:3] for call in calls if call[:2] == ["issue", "reopen"]], [["issue", "reopen", "336"]])

    def test_multiple_trusted_matches_still_fail_closed(self):
        self.event["conclusion"] = "failure"
        self.data["issues"] = [
            {"number": 336, "title": TITLE, "state": "open", "user": {"login": "github-actions[bot]"}},
            {"number": 600, "title": TITLE, "state": "open", "user": {"login": "github-actions[bot]"}},
        ]
        code, calls = self.exercise()
        self.assertNotEqual(code, 0)
        self.assertFalse(any(call[0] == "issue" for call in calls))

    def test_failure_without_jobs_still_creates_alert(self):
        self.event["conclusion"] = "failure"
        self.data["jobs"] = []
        self.data["issues"] = []
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertTrue(any(call[:2] == ["issue", "create"] for call in calls))

    def test_cancelled_and_timed_out_runs_report_jobs_on_later_pages(self):
        for conclusion in ("cancelled", "timed_out"):
            with self.subTest(conclusion=conclusion):
                self.event["conclusion"] = conclusion
                self.data["issues"] = []
                self.data["job_pages"] = [
                    [{"name": "successful job", "html_url": "https://example.invalid/1", "conclusion": "success"}],
                    [{"name": "oci-images (node) / build (x86_64)", "html_url": "https://example.invalid/2", "conclusion": conclusion}],
                ]
                code, calls = self.exercise()
                self.assertEqual(code, 0)
                create = [call for call in calls if call[:2] == ["issue", "create"]][-1]
                body = create[create.index("--body") + 1]
                self.assertIn(f"oci-images (node) / build (x86_64)](https://example.invalid/2) ({conclusion})", body)
                self.assertNotIn("successful job", body)
                self.assertFalse(any(call[:2] == ["issue", "close"] for call in calls))

    def test_strangers_issue_with_alert_title_is_ignored(self):
        self.event["conclusion"] = "failure"
        self.data["issues"] = [{"number": 999, "title": TITLE, "state": "open", "user": {"login": "someone-else"}}]
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertEqual(len([call for call in calls if call[:2] == ["issue", "create"]]), 1)
        self.assertFalse(any("999" in call for call in calls))

    def test_success_without_alert_does_not_create_one(self):
        self.data["issues"] = []
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        self.assertFalse(any(call[:2] in (["issue", "create"], ["issue", "close"]) for call in calls))

    def test_failed_jobs_lookup_stops_before_issue_mutation(self):
        self.event["conclusion"] = "failure"
        self.data["jobs_error"] = True
        code, calls = self.exercise()
        self.assertNotEqual(code, 0)
        self.assertFalse(any(call[0] == "issue" for call in calls))

    def test_unrelated_runs_are_ignored(self):
        for key, value in (("event", "pull_request"), ("head_branch", "other"), ("conclusion", "neutral")):
            with self.subTest(key=key):
                original = self.event[key]
                self.event[key] = value
                code, calls = self.exercise()
                self.assertEqual((code, calls), (0, []))
                self.event[key] = original

    def test_failed_scheduled_publisher_creates_its_own_alert(self):
        self.event.update(name="Printing runtime layer", event="schedule", conclusion="failure")
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        create = next(call for call in calls if call[:2] == ["issue", "create"])
        self.assertEqual(create[create.index("--title") + 1], "[CI] Printing runtime layer failed on main")

    def test_skipped_pr_only_jobs_stay_out_of_failure_alerts(self):
        self.event.update(name="Printing runtime layer", event="schedule", conclusion="failure")
        self.data["issues"] = []
        self.data["jobs"] = [
            {"name": "verify", "html_url": "https://example.invalid/verify", "conclusion": "skipped"},
            {"name": "build (x86_64)", "html_url": "https://example.invalid/build-x86", "conclusion": "failure"},
            {"name": "build (aarch64)", "html_url": "https://example.invalid/build-arm", "conclusion": "success"},
            {"name": "manifest", "html_url": "https://example.invalid/manifest", "conclusion": "skipped"},
        ]
        code, calls = self.exercise()
        self.assertEqual(code, 0)
        create = next(call for call in calls if call[:2] == ["issue", "create"])
        body = create[create.index("--body") + 1]
        self.assertIn("- [build (x86_64)](https://example.invalid/build-x86) (failure)", body)
        self.assertNotIn("verify", body)
        self.assertNotIn("manifest", body)
        self.assertNotIn("(skipped)", body)


if __name__ == "__main__":
    unittest.main()
