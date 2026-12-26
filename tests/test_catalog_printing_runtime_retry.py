"""Pin that printing-runtime-layer.yml rides out a short ghcr.io outage."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github/workflows/printing-runtime-layer.yml").read_text()


class PrintingRuntimeRetryTest(unittest.TestCase):
    def test_every_registry_write_is_retried(self):
        self.assertGreaterEqual(WORKFLOW.count("./.github/actions/ghcr-login"), 2)
        self.assertNotIn("podman login ghcr.io", WORKFLOW)
        action = (ROOT / ".github/actions/ghcr-login/action.yml").read_text()
        logins = [line for line in action.splitlines() if "podman login ghcr.io" in line]
        self.assertGreaterEqual(len(logins), 2)
        for line in logins:
            self.assertIn("scripts/retry-backoff.sh", line, line)
        for command in ("podman push", "skopeo copy", "docker buildx imagetools create"):
            lines = [line for line in WORKFLOW.splitlines() if command in line]
            self.assertTrue(lines, f"no {command} found")
            for line in lines:
                self.assertIn("scripts/retry-backoff.sh", line, line)


if __name__ == "__main__":
    unittest.main()
