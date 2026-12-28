"""The postgres image must let its non-root user create the data directory.

PostgreSQL refuses a data directory owned by another user, and the BuildStream
sandbox cannot chown to the image's UID. So the image must not ship ``data/``
at all, only a parent that any UID can write to, and ``initdb`` creates the
rest. The smoke test runs ``postgres --version``, which never opens the data
directory, so it cannot catch a regression here (#779).
"""

from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402


class PostgresDataDirTests(unittest.TestCase):
    def test_image_user_can_create_the_data_directory(self):
        record = next(r for r in catalog.load_all() if r["name"] == "postgres")
        self.assertEqual(record["entrypoint"][-1], "/var/lib/postgresql/data")

        with tempfile.TemporaryDirectory() as layer:
            parent = Path(layer) / "var/lib/postgresql"
            # elements/postgres/postgres.bst installs this scaffold.
            (parent / "data").mkdir(parents=True)
            script = record["slim"]["extra"].replace("/layer", layer)
            subprocess.run(["sh", "-euc", script], check=True)

            self.assertFalse(
                (parent / "data").exists(),
                "a data directory shipped in the image is owned by root, and "
                "postgres refuses to use it",
            )
            self.assertTrue(
                parent.stat().st_mode & stat.S_IWOTH,
                "initdb runs as 65532 and must be able to create data/ here",
            )


if __name__ == "__main__":
    unittest.main()
