"""Check that every Cosign install step names an explicit, recent release.

Without `cosign-release`, cosign-installer installs its own default, which
lags behind Cosign releases and can carry published security flaws.

Steps may name different releases: Renovate updates them on separate branches,
so each one only has to be an exact version no older than MINIMUM.
"""
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
MINIMUM = (3, 1, 7)


def _install_steps():
    """Yield (file, step) for every cosign-installer step in CI YAML."""
    for folder in ("workflows", "actions"):
        for path in sorted((ROOT / ".github" / folder).rglob("*.y*ml")):
            document = yaml.safe_load(path.read_text())
            # Workflows keep steps under jobs, composite actions under runs.
            blocks = list(document.get("jobs", {}).values())
            blocks.append(document.get("runs", {}))
            for block in blocks:
                for step in block.get("steps", []):
                    if step.get("uses", "").startswith("sigstore/cosign-installer@"):
                        yield path.relative_to(ROOT).as_posix(), step


class CosignVersionTests(unittest.TestCase):
    def test_every_install_step_names_the_release(self):
        steps = list(_install_steps())
        self.assertTrue(
            any(name.startswith(".github/workflows/") for name, _ in steps),
            "no cosign-installer step found in the workflows")
        self.assertTrue(
            any(name.startswith(".github/actions/") for name, _ in steps),
            "no cosign-installer step found in the composite actions")
        for name, step in steps:
            with self.subTest(file=name, step=step.get("name")):
                release = str(step.get("with", {}).get("cosign-release"))
                match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", release)
                self.assertIsNotNone(
                    match, f"cosign-release must be an exact vX.Y.Z, got {release}")
                self.assertGreaterEqual(tuple(map(int, match.groups())), MINIMUM)


if __name__ == "__main__":
    unittest.main()
