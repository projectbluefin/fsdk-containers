"""Pin that oci-images.yml rides out a short ghcr.io outage (issue #336)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github/workflows/oci-images.yml").read_text()
GHCR_LOGIN = (ROOT / ".github/actions/ghcr-login/action.yml").read_text()
HELPER = ROOT / "scripts/retry-backoff.sh"


class OciImagesRetryTest(unittest.TestCase):
    def test_every_login_is_retried(self):
        self.assertGreaterEqual(WORKFLOW.count("./.github/actions/ghcr-login"), 3)
        self.assertNotIn("podman login ghcr.io", WORKFLOW)
        logins = [l for l in GHCR_LOGIN.splitlines() if "podman login ghcr.io" in l]
        self.assertGreaterEqual(len(logins), 2)
        for line in logins:
            self.assertIn("scripts/retry-backoff.sh", line, line)

    def test_push_is_retried(self):
        self.assertRegex(
            WORKFLOW, r"scripts/retry-backoff\.sh just push-staging")

    def test_manifest_staging_probe_is_retried(self):
        self.assertRegex(
            WORKFLOW,
            r'RETRY_DELAYS="10 20 40" scripts/retry-backoff\.sh skopeo inspect --no-tags')

    def test_every_cosign_sign_is_retried(self):
        signs = [l for l in WORKFLOW.splitlines() if "cosign sign" in l]
        self.assertGreaterEqual(len(signs), 2)
        for line in signs:
            self.assertIn("scripts/retry-backoff.sh cosign sign", line, line)

    def test_cosign_install_is_bounded_and_retried(self):
        first = (
            "      - name: Install Cosign\n"
            "        id: cosign\n"
            "        continue-on-error: true\n"
            "        timeout-minutes: 3\n"
            "        uses: sigstore/cosign-installer@")
        retry = (
            "      - name: Install Cosign (retry)\n"
            "        if: steps.cosign.outcome != 'success'\n"
            "        timeout-minutes: 3\n"
            "        uses: sigstore/cosign-installer@")
        installs = WORKFLOW.count("uses: sigstore/cosign-installer@")
        self.assertGreaterEqual(installs, 4)
        self.assertEqual(WORKFLOW.count(first), installs // 2)
        self.assertEqual(WORKFLOW.count(retry), installs // 2)

    def test_helper_backoff(self):
        text = HELPER.read_text()
        self.assertIn("15 30 60 120", text)
        self.assertTrue(re.search(r"\bsleep\b", text))


if __name__ == "__main__":
    unittest.main()
