"""PAPPL v1.4.13 must keep its security backports until the pin moves."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).parents[1]
ELEMENT = ROOT / "elements" / "printing" / "pappl.bst"
QUEUE = ROOT / "patches" / "printing" / "pappl"

# One line only the fix adds, per upstream advisory.
FIXES = {
    "GHSA-32m3-mgjc-h7cr": "+    attr = ippGetNextAttribute(client->request);",
    "GHSA-prgm-7p9m-mv3x": "+      if (intvalue < IPP_ORIENT_PORTRAIT || intvalue > IPP_ORIENT_NONE)",
    "CVE-2026-144437 (zero scaled size)": "+  if (xsize < 1)",
    "CVE-2026-144437 (no resolution)": "+  if (ppi <= 0)",
    "CVE-2026-144438": "+  long\t\t\tpixel0,\t\t// Temporary pixel value",
}


class PapplSecurityPatchTests(unittest.TestCase):
    def test_pinned_release_carries_the_security_fixes(self):
        track = re.search(r"^  track: (\S+)$", ELEMENT.read_text(), re.M).group(1)
        if track != "v1.4.13":
            self.skipTest(f"PAPPL moved to {track}; drop this test with the patches it replaces")
        added = {
            line
            for patch in QUEUE.glob("*.patch")
            for line in patch.read_text().splitlines()
        }
        for advisory, line in FIXES.items():
            with self.subTest(advisory=advisory):
                self.assertIn(line, added)


if __name__ == "__main__":
    unittest.main()
