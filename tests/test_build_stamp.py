"""Release stamp: a ui/dist change without `python tools/stamp_build.py <new version>` fails here."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import stamp_build  # noqa: E402


class BuildStampTests(unittest.TestCase):
    def setUp(self):
        self.b = stamp_build.read_build()

    def test_ui_hash_matches_the_last_stamp(self):
        self.assertEqual(stamp_build.ui_hash(), self.b["UI_HASH"],
                         "ui/dist changed: run python tools/stamp_build.py <new version>")

    def test_manifest_version_matches_build(self):
        version = json.loads((ROOT / "app.json").read_text())["version"]
        self.assertEqual(version, self.b["VERSION"])
        self.assertTrue(self.b["BUILD"].startswith(version + "-"))
        self.assertNotEqual(version, "0.0.1")

    def test_every_sibling_import_carries_the_same_build(self):
        # One page must never load two copies of voice-store.mjs: every sibling specifier uses the same ?v.
        for p in stamp_build.ui_files():
            for spec in re.findall(r"from '\./([A-Za-z0-9_\-]+\.mjs)(\?v=[^']*)?'", p.read_text()):
                self.assertEqual(spec[1], "?v=" + self.b["BUILD"], f"{p.name}: {spec[0]}")


if __name__ == "__main__":
    unittest.main()
