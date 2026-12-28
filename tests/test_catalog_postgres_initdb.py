"""The postgres image's initdb must be able to create a database (#783).

Upstream ``initdb`` starts ``postgres`` through ``popen()``/``system()``, which
need the ``/bin/sh`` that the slim recipe deletes. ``patches/postgres`` removes
that need. ``just verify`` proves it by running ``initdb`` as the smoke test;
these tests keep the smoke test and the patch wired up.
"""

from pathlib import Path
import json
import sys
import unittest

import yaml

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402


class PostgresInitdbTests(unittest.TestCase):
    def test_smoke_creates_a_cluster_where_the_entrypoint_expects_it(self):
        record = catalog.load_record(ROOT / "catalog" / "postgres.yaml")
        smoke = record["smoke"]
        self.assertEqual(smoke["entrypoint_override"], ["/usr/bin/initdb"])
        self.assertEqual(smoke["args"][:2], record["entrypoint"][1:])
        self.assertNotIn("--version", smoke["args"])

    def test_patch_queue_is_applied_and_triggers_a_postgres_build(self):
        element = yaml.safe_load(
            (ROOT / "elements" / "postgres" / "postgres.bst").read_text()
        )
        queues = [s["path"] for s in element["sources"] if s["kind"] == "patch_queue"]
        self.assertEqual(queues, ["patches/postgres"])
        self.assertTrue(list((ROOT / "patches" / "postgres").glob("*.patch")))

        targets = json.loads((ROOT / "elements" / "targets.json").read_text())
        self.assertIn("patches/postgres/", targets["image_paths"]["postgres"])


if __name__ == "__main__":
    unittest.main()
