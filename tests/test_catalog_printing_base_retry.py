"""Pin that printing-base.yml rides out short ghcr.io and Sigstore outages (#678)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = ROOT / ".github/workflows/printing-base.yml"
WORKFLOW = WORKFLOW_PATH.read_text()
# The printing recipes live in the lane module imported by the Justfile.
JUSTFILE = (ROOT / "just/printing.just").read_text()
HELPER = ROOT / "scripts/retry-backoff.sh"
DIGEST = "sha256:" + "a" * 64


class PrintingBaseRetryTest(unittest.TestCase):
    @staticmethod
    def _command_lines(needle):
        return [
            line for line in WORKFLOW.splitlines()
            if needle in line and not line.lstrip().startswith("#")
        ]

    def test_every_login_is_retried(self):
        self.assertIn("./.github/actions/ghcr-login", WORKFLOW)
        self.assertNotIn("podman login ghcr.io", WORKFLOW)
        action = (ROOT / ".github/actions/ghcr-login/action.yml").read_text()
        logins = [
            line for line in action.splitlines()
            if "podman login ghcr.io" in line and not line.lstrip().startswith("#")
        ]
        self.assertGreaterEqual(len(logins), 2)
        for line in logins:
            self.assertIn("scripts/retry-backoff.sh", line, line)

    def test_push_is_retried(self):
        pushes = self._command_lines("podman push")
        self.assertTrue(pushes, "no podman push found in printing-base.yml")
        for line in pushes:
            self.assertIn("scripts/retry-backoff.sh", line, line)

    def test_cosign_sign_is_retried(self):
        signs = self._command_lines("cosign sign")
        self.assertTrue(signs, "no cosign sign found in printing-base.yml")
        for line in signs:
            self.assertIn("scripts/retry-backoff.sh", line, line)

    def test_cosign_verify_is_retried(self):
        verifies = self._command_lines("cosign verify")
        self.assertTrue(verifies, "no cosign verify found in printing-base.yml")
        for line in verifies:
            self.assertIn("scripts/retry-backoff.sh", line, line)

    def test_bundle_build_is_retried_as_a_whole(self):
        # git fetch timeouts are SourceError(temporary=False), so
        # --network-retries cannot retry them; the build itself must be retried.
        recipe = JUSTFILE.split("\nprinting-base-bundle TAG", 1)[1]
        recipe = recipe.split("\n[group(", 1)[0]
        builds = [
            line for line in recipe.splitlines()
            if "just bst" in line and " build" in line
            and not line.lstrip().startswith("#")
        ]
        self.assertEqual(len(builds), 1, builds)
        self.assertIn("scripts/retry-backoff.sh just bst", builds[0])

    def _run_push_and_sign(self, sign_failures=0, verify_failures=0):
        data = yaml.safe_load(WORKFLOW)
        step = next(
            s for s in data["jobs"]["bundle"]["steps"]
            if s.get("name") == "Push and sign"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            work = Path(tmpdir)
            bin_dir = work / "bin"
            bin_dir.mkdir()
            retry_dst = work / "scripts" / "retry-backoff.sh"
            retry_dst.parent.mkdir()
            shutil.copy2(HELPER, retry_dst)

            calls = work / "calls.log"
            calls.write_text("")
            gh_env = work / "github_env"
            gh_env.write_text("")

            podman = bin_dir / "podman"
            podman.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'echo "podman $*" >> "$CALLS"\n'
                'if [[ "$1" == push && "$2" == --digestfile ]]; then\n'
                '  printf "%s\\n" "$STUB_DIGEST" > "$3"\n'
                "fi\n"
            )
            podman.chmod(0o755)

            cosign = bin_dir / "cosign"
            cosign.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'sub="$1"\n'
                'echo "cosign $*" >> "$CALLS"\n'
                'count_file="$STATE_DIR/$sub"\n'
                "count=0\n"
                '[[ ! -f "$count_file" ]] || read -r count < "$count_file"\n'
                "count=$((count + 1))\n"
                'echo "$count" > "$count_file"\n'
                'if [[ "$sub" == sign && "$count" -le "$SIGN_FAILURES" ]]; then\n'
                '  echo "rekor 500 on sign attempt $count" >&2\n'
                "  exit 1\n"
                "fi\n"
                'if [[ "$sub" == verify && "$count" -le "$VERIFY_FAILURES" ]]; then\n'
                '  echo "transient verify failure on attempt $count" >&2\n'
                "  exit 1\n"
                "fi\n"
            )
            cosign.chmod(0o755)

            state_dir = work / "state"
            state_dir.mkdir()
            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "BUNDLE_REPO": "ghcr.io/example/printing-base-devel",
                "TAGS": "x86_64-key x86_64-latest",
                "SIGNER": "https://github.com/projectbluefin/fsdk-containers/.github/workflows/printing-base.yml@refs/heads/main",
                "GITHUB_ENV": str(gh_env),
                "RETRY_DELAYS": "0 0 0 0",
                "CALLS": str(calls),
                "STATE_DIR": str(state_dir),
                "STUB_DIGEST": DIGEST,
                "SIGN_FAILURES": str(sign_failures),
                "VERIFY_FAILURES": str(verify_failures),
            }
            result = subprocess.run(
                ["bash", "-e", "-c", step["run"]],
                cwd=work,
                env=env,
                text=True,
                capture_output=True,
            )
            return result, calls.read_text().splitlines(), gh_env.read_text()

    def test_transient_cosign_failures_recover(self):
        result, calls, gh_env = self._run_push_and_sign(
            sign_failures=2, verify_failures=1
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        sign_calls = [c for c in calls if c.startswith("cosign sign ")]
        verify_calls = [c for c in calls if c.startswith("cosign verify ")]
        self.assertEqual(len(sign_calls), 3)
        self.assertEqual(len(verify_calls), 3)
        self.assertIn(f"DIGEST={DIGEST}\n", gh_env)
        # Verify retry annotations are written to stderr so `>/dev/null` on
        # `cosign verify` does not discard them.
        self.assertEqual(
            result.stderr.count("::warning::attempt 1/5 failed (exit 1); retrying in 0s"),
            2,
            result.stderr,
        )

    def test_persistent_cosign_sign_failure_fails_closed(self):
        result, calls, gh_env = self._run_push_and_sign(sign_failures=10)
        self.assertNotEqual(result.returncode, 0)
        sign_calls = [c for c in calls if c.startswith("cosign sign ")]
        self.assertEqual(len(sign_calls), 5)
        self.assertEqual(gh_env, "")
        self.assertIn(
            "::error::command failed after 5 attempts: cosign",
            result.stderr,
        )

    def test_persistent_cosign_verify_failure_emits_error_to_stderr(self):
        result, calls, _ = self._run_push_and_sign(verify_failures=10)
        self.assertNotEqual(result.returncode, 0)
        verify_calls = [c for c in calls if c.startswith("cosign verify ")]
        self.assertEqual(len(verify_calls), 5)
        self.assertIn(
            "::error::command failed after 5 attempts: cosign",
            result.stderr,
        )


if __name__ == "__main__":
    unittest.main()
