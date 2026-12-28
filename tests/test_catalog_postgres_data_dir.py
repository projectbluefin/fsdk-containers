"""The postgres image must not ship a root-owned PGDATA directory (#779).

PostgreSQL refuses a data directory owned by another user, and the BuildStream
sandbox cannot chown to the image's UID (65532:65532). Shipping
``/var/lib/postgresql/data`` (even with 0777) leaves it root-owned, and
shipping it with 0700 locks out UID 65532 completely. Instead, the image must
ship only a world-writable ``/var/lib/postgresql`` parent with no ``data/``
directory inside, and declare ``var/lib/postgresql/data/`` in
``gates.forbid_paths`` so ``just verify`` catches any regression on the built
OCI image.
"""

from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402


class PostgresDataDirTests(unittest.TestCase):
    def setUp(self):
        self.record = catalog.load_record(ROOT / "catalog" / "postgres.yaml")

    def test_gates_require_parent_and_forbid_data_dir(self):
        self.assertEqual(self.record["entrypoint"][-1], "/var/lib/postgresql/data")
        gates = self.record.get("gates", {})
        require_paths = gates.get("require_paths", [])
        forbid_paths = gates.get("forbid_paths", [])

        self.assertIn("var/lib/postgresql/", require_paths)
        self.assertNotIn("var/lib/postgresql/data/", require_paths)
        self.assertIn(
            "var/lib/postgresql/data/",
            forbid_paths,
            "just verify must fail if a root-owned data/ directory reappears",
        )

    def test_slim_extra_ships_writable_parent_without_data_dir(self):
        script = self.record["slim"]["extra"]

        for initial_state in ("empty", "parent_only", "with_data"):
            with self.subTest(initial_state=initial_state):
                with tempfile.TemporaryDirectory() as layer:
                    parent = Path(layer) / "var/lib/postgresql"
                    if initial_state == "with_data":
                        (parent / "data").mkdir(parents=True)
                    elif initial_state == "parent_only":
                        parent.mkdir(parents=True)

                    subprocess.run(
                        ["sh", "-euc", script.replace("/layer", layer)],
                        check=True,
                    )

                    self.assertTrue(
                        parent.is_dir(),
                        "/var/lib/postgresql must exist in the image layer",
                    )
                    self.assertFalse(
                        (parent / "data").exists(),
                        "a data/ directory shipped in the image is owned by "
                        "root, and postgres refuses to use it",
                    )
                    mode = stat.S_IMODE(parent.stat().st_mode)
                    self.assertEqual(
                        mode,
                        0o777,
                        f"/var/lib/postgresql must be 0777 so UID 65532 can "
                        f"create data/ inside it (got {oct(mode)})",
                    )

    def test_postgres_element_does_not_create_data_dir(self):
        element = yaml.safe_load(
            (ROOT / "elements" / "postgres" / "postgres.bst").read_text()
        )
        install_cmds = element["config"]["install-commands"]
        for cmd in install_cmds:
            self.assertNotIn(
                "var/lib/postgresql/data",
                cmd,
                "elements/postgres/postgres.bst must not pre-create "
                "var/lib/postgresql/data",
            )


if __name__ == "__main__":
    unittest.main()
