"""Run the two publishing helper scripts against stub tools.

``scripts/git-push-token.sh`` handles a write token and
``scripts/register-artifacthub.sh`` changes public Artifact Hub records. Both
only run for real after a merge, so a mistake in either is invisible to pull
request checks unless these tests execute them.
"""

import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PUSH = ROOT / "scripts/git-push-token.sh"
REGISTER = ROOT / "scripts/register-artifacthub.sh"

# Every stub appends its name and arguments to $CALLS as one JSON line.
RECORD = """#!/usr/bin/env python3
import json, os, sys
name = os.path.basename(sys.argv[0])
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps([name, *sys.argv[1:]]) + "\\n")
"""
GIT = RECORD + 'print("GIT RAN", flush=True)\n'
JUST = RECORD + 'print("26.08\\n26.08.1")\n'
# A search answers with the next entry of $SEARCHES; the last one repeats.
CURL = RECORD + """
if sys.argv[-1].endswith("/repositories/search"):
    answers = json.loads(os.environ["SEARCHES"])
    with open(os.environ["CALLS"]) as log:
        done = sum("/repositories/search" in line for line in log)
    print(json.dumps(answers[min(done, len(answers)) - 1]))
"""


class HelperCase(unittest.TestCase):
    stubs = {}

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.calls_file = self.work / "calls"
        self.calls_file.touch()
        stub_dir = self.work / "bin"
        stub_dir.mkdir()
        for name, body in self.stubs.items():
            stub = stub_dir / name
            stub.write_text(body)
            stub.chmod(0o755)
        self.path = f"{stub_dir}:{os.environ['PATH']}"

    def run_script(self, script, *args, **env):
        return subprocess.run(
            ["bash", str(script), *args],
            cwd=self.work,
            env={"PATH": self.path, "CALLS": str(self.calls_file), **env},
            capture_output=True,
            text=True,
            timeout=30,
        )

    def calls(self, name=None):
        lines = self.calls_file.read_text().splitlines()
        calls = [json.loads(line) for line in lines]
        return [call for call in calls if name in (None, call[0])]


class GitPushTokenTest(HelperCase):
    stubs = {"git": GIT}
    # Long enough that base64 without -w0 would wrap the header.
    token = "ghs_" + "x" * 100

    def test_token_travels_only_in_the_header_and_is_masked_first(self):
        result = self.run_script(PUSH, "owner/repo", "auto/bump", GH_TOKEN=self.token)

        self.assertEqual(result.returncode, 0, result.stderr)
        encoded = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        self.assertEqual(self.calls(), [[
            "git", "-c",
            f"http.https://github.com/.extraheader=AUTHORIZATION: basic {encoded}",
            "push", "https://github.com/owner/repo.git",
            "HEAD:refs/heads/auto/bump",
        ]])
        self.assertEqual(
            result.stdout.splitlines(), [f"::add-mask::{encoded}", "GIT RAN"])
        self.assertNotIn(self.token, result.stdout + result.stderr)

    def test_force_is_passed_only_on_request(self):
        result = self.run_script(
            PUSH, "owner/repo", "auto/bump", "--force", GH_TOKEN=self.token)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls()[0][3:5], ["push", "--force"])

    def test_bad_input_stops_before_git_runs(self):
        cases = {
            "no branch": (["owner/repo"], {"GH_TOKEN": self.token}),
            "unknown flag": (
                ["owner/repo", "b", "--mirror"], {"GH_TOKEN": self.token}),
            "no token": (["owner/repo", "b"], {}),
            "empty token": (["owner/repo", "b"], {"GH_TOKEN": ""}),
        }
        for name, (args, env) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.run_script(PUSH, *args, **env).returncode, 2)
                self.assertEqual(self.calls(), [])


class RegisterArtifactHubTest(HelperCase):
    stubs = {"curl": CURL, "just": JUST, "oras": RECORD, "sleep": RECORD}
    url = "oci://ghcr.io/projectbluefin/node"
    ours = [{"url": url, "repository_id": "our-id"}]
    # The search endpoint is not trusted to return only the exact image.
    other = [{"url": url + "-extra", "repository_id": "other-id"}]

    def register(self, *searches, **env):
        return self.run_script(REGISTER, **{
            "IMAGE": "node",
            "BUILD_IMAGE_REGISTRY": "ghcr.io/projectbluefin",
            "ARTIFACT_HUB_KEY_ID": "key-id",
            "ARTIFACT_HUB_KEY_SECRET": "key-secret",
            "SEARCHES": json.dumps(searches),
            **env,
        })

    def writes(self):
        """(method, URL, payload) of each request that changes Artifact Hub."""
        return [
            (call[call.index("--request") + 1],
             next(arg for arg in call if arg.startswith("https://")),
             json.loads(call[call.index("--data") + 1]))
            for call in self.calls("curl") if "--request" in call
        ]

    def test_missing_credentials_skip_without_any_request(self):
        for name in ("ARTIFACT_HUB_KEY_ID", "ARTIFACT_HUB_KEY_SECRET"):
            with self.subTest(name):
                result = self.register(self.ours, **{name: ""})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("registration skipped", result.stdout)
                self.assertEqual(self.calls(), [])

    def test_registered_image_is_updated_not_created_again(self):
        result = self.register(self.other + self.ours)

        self.assertEqual(result.returncode, 0, result.stderr)
        [(method, url, payload)] = self.writes()
        self.assertEqual(method, "PUT")
        self.assertTrue(url.endswith("/repositories/org/projectbluefin/node"), url)
        self.assertEqual(payload["url"], self.url)
        self.assertEqual(
            payload["data"]["tags"], [{"name": "26.08", "mutable": True}])
        metadata = (self.work / "artifacthub-repo.yml").read_text()
        self.assertIn('repositoryID: "our-id"', metadata)
        [push] = self.calls("oras")
        self.assertEqual(
            push[1:3], ["push", "ghcr.io/projectbluefin/node:artifacthub.io"])

    def test_new_image_is_created_then_polled_until_indexed(self):
        result = self.register(self.other, self.other, self.ours)

        self.assertEqual(result.returncode, 0, result.stderr)
        [(method, url, _)] = self.writes()
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/repositories/org/projectbluefin"), url)
        self.assertEqual(len(self.calls("sleep")), 1)
        metadata = (self.work / "artifacthub-repo.yml").read_text()
        self.assertIn('repositoryID: "our-id"', metadata)

    def test_never_indexed_image_fails_without_publishing_metadata(self):
        result = self.register(self.other)

        self.assertEqual(result.returncode, 1)
        self.assertIn(self.url, result.stderr)
        self.assertEqual(self.calls("oras"), [])
        self.assertFalse((self.work / "artifacthub-repo.yml").exists())


if __name__ == "__main__":
    unittest.main()
