"""The PAPPL media validation backport must keep its changes to the upstream fix."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).parents[1]
ELEMENT = ROOT / "elements" / "printing" / "pappl.bst"
PATCH = ROOT / "patches" / "printing" / "pappl" / "security-4-job-attribute-groups.patch"


class PapplMediaValidationPatchTests(unittest.TestCase):
    def setUp(self):
        track = re.search(r"^  track: (\S+)$", ELEMENT.read_text(), re.M).group(1)
        if track != "v1.4.13":
            self.skipTest(f"PAPPL moved to {track}; see pappl-media-validation.md")
        self.added = "\n".join(
            line[1:] for line in PATCH.read_text().splitlines() if line.startswith("+")
        )

    def test_media_check_keeps_earlier_failures(self):
        self.assertNotRegex(self.added, r"valid = valid_media_(size|col)\(")
        self.assertIn("if (!valid_media_size(client, attr, exact))", self.added)
        self.assertIn("if (!valid_media_col(client, media_col, exact))", self.added)

    def test_ignored_media_removes_unchecked_duplicates(self):
        self.assertIn(
            "while ((media = ippFindAttribute(client->request, name, IPP_TAG_ZERO)) != NULL)",
            self.added,
        )

    def test_size_name_is_checked_before_dimensions(self):
        body = self.added[self.added.rindex("\nvalid_media_size(") :]
        self.assertLess(body.index('"media-size-name", IPP'), body.index('"media-size", IPP'))

    def test_job_impressions_is_accepted_as_an_operation_attribute(self):
        self.assertEqual(
            self.added.count(
                "if (ippGetGroupTag(attr) != IPP_TAG_OPERATION && ippGetGroupTag(attr) != IPP_TAG_JOB)"
            ),
            1,
        )

    def test_ignored_orientation_removes_unchecked_duplicates(self):
        self.assertRegex(
            self.added,
            r'while \(\(attr = ippFindAttribute\(client->request, "orientation-requested", IPP_TAG_ZERO\)\) != NULL\)\n\s+ippDeleteAttribute\(client->request, attr\);',
        )


if __name__ == "__main__":
    unittest.main()
