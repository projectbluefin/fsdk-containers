"""Pin that printing-base.yml rides out a short ghcr.io outage (#678)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github/workflows/printing-base.yml").read_text()


class PrintingBaseRetryTest(unittest.TestCase):
    def test_every_login_is_retried(self):
        logins = [l for l in WORKFLOW.splitlines() if "podman login ghcr.io" in l]
        self.assertGreaterEqual(len(logins), 2)
        for line in logins:
            self.assertIn("scripts/retry-backoff.sh", line, line)

    def test_push_is_retried(self):
        pushes = [l for l in WORKFLOW.splitlines() if "podman push" in l]
        self.assertTrue(pushes, "no podman push found in printing-base.yml")
        for line in pushes:
            self.assertIn("scripts/retry-backoff.sh", line, line)


if __name__ == "__main__":
    unittest.main()