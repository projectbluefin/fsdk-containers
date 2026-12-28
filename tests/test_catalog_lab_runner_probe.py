"""The lab-runner probe must run every CLI the contract says is executed."""

from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class LabRunnerProbeTests(unittest.TestCase):
    def test_probe_runs_the_contract_clis(self):
        record = yaml.safe_load((ROOT / "catalog/lab-runner.yaml").read_text())
        commands = [part.strip() for part in record["smoke"]["shell_probe"].split("&&")]
        for command in (
            "kubectl version --client >/dev/null",
            "virtctl version --client >/dev/null",
            "just --version",
        ):
            self.assertIn(command, commands)


if __name__ == "__main__":
    unittest.main()
