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
        # A release build `<version>-<date>.<n>` or a dev build of the SAME version `<version>+dev.<date>.<n>`.
        version = json.loads((ROOT / "app.json").read_text())["version"]
        self.assertEqual(version, self.b["VERSION"])
        self.assertRegex(self.b["BUILD"], rf"^{re.escape(version)}(-\d{{8}}\.\d+|\+dev\.\d{{8}}\.\d+)$")
        self.assertNotEqual(version, "0.0.1")

    def test_every_sibling_import_carries_the_same_build(self):
        # One page must never load two copies of voice-store.mjs: every sibling specifier uses the same ?v.
        for p in stamp_build.ui_files():
            for spec in re.findall(r"from '\./([A-Za-z0-9_\-]+\.mjs)(\?v=[^']*)?'", p.read_text()):
                self.assertEqual(spec[1], "?v=" + self.b["BUILD"], f"{p.name}: {spec[0]}")


class StampToolTests(unittest.TestCase):
    """The real tools/stamp_build.py on a throwaway copy of the repo's app.json and ui/dist."""

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(ROOT / "ui", self.root / "ui")
        shutil.copy(ROOT / "app.json", self.root / "app.json")
        self.saved = (stamp_build.ROOT, stamp_build.DIST, stamp_build.BUILD_FILE)
        stamp_build.ROOT, stamp_build.DIST = self.root, self.root / "ui" / "dist"
        stamp_build.BUILD_FILE = stamp_build.DIST / "build.mjs"
        self.version = json.loads((self.root / "app.json").read_text())["version"]

    def tearDown(self):
        stamp_build.ROOT, stamp_build.DIST, stamp_build.BUILD_FILE = self.saved
        self.tmp.cleanup()

    def touch_ui(self):
        p = stamp_build.DIST / "cues.mjs"
        p.write_text(p.read_text() + "\n// change\n")

    def test_dev_stamp_keeps_version_and_counts_up(self):
        import contextlib
        import io
        self.touch_ui()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stamp_build.main(["x", "--dev"]), 0)
            first = stamp_build.read_build()["BUILD"]
            self.touch_ui()
            self.assertEqual(stamp_build.main(["x", "--dev"]), 0)
        second = stamp_build.read_build()
        self.assertTrue(stamp_build.is_dev(first) and first.startswith(self.version + "+dev."))
        self.assertEqual(int(second["BUILD"].rsplit(".", 1)[1]), int(first.rsplit(".", 1)[1]) + 1)
        self.assertEqual(second["UI_HASH"], stamp_build.ui_hash())
        self.assertEqual(json.loads((self.root / "app.json").read_text())["version"], self.version)
        self.assertIn(f"?v={second['BUILD']}'", (stamp_build.DIST / "voice-store.mjs").read_text())

    def test_release_stamp_needs_a_new_version_after_a_change_or_a_dev_build(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.touch_ui()
            self.assertEqual(stamp_build.main(["x"]), 2, "UI changed: same version refused")
            self.assertEqual(stamp_build.main(["x", "--dev"]), 0)
            self.assertEqual(stamp_build.main(["x"]), 2, "a dev build cannot become a release of the same version")
            self.assertEqual(stamp_build.main(["x", "9.9.9"]), 0)
        b = stamp_build.read_build()
        self.assertRegex(b["BUILD"], r"^9\.9\.9-\d{8}\.1$")
        self.assertEqual(json.loads((self.root / "app.json").read_text())["version"], "9.9.9")


if __name__ == "__main__":
    unittest.main()
