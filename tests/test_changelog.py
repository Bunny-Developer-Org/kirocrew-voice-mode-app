"""A release needs a finished CHANGELOG section for the app.json version (the format KiroCrew's own CHANGELOG uses)."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import release  # noqa: E402

TEXT = (ROOT / "CHANGELOG.md").read_text("utf-8")
VERSION = json.loads((ROOT / "app.json").read_text("utf-8"))["version"]


class ChangelogTests(unittest.TestCase):
    def test_app_version_has_a_finished_section(self):
        body = release.section(TEXT, VERSION)
        self.assertIsNotNone(body, f"CHANGELOG.md has no '## [{VERSION}] - YYYY-MM-DD' section; see RELEASING.md")
        self.assertTrue(body)
        self.assertNotIn("TODO", body)

    def test_newest_section_is_the_app_version(self):
        first = next(m for m in (release.HEADING_RE.match(l) for l in TEXT.splitlines()) if m)
        self.assertEqual(first.group("version"), VERSION)

    def test_headings_are_dated_semver_newest_first(self):
        found = [m for m in (release.HEADING_RE.match(l) for l in TEXT.splitlines()) if m]
        for m in found:
            self.assertRegex(m.group("version"), r"^\d+\.\d+\.\d+$")
            self.assertTrue(m.group("date"), f"{m.group('version')} has no date")
        keys = [tuple(map(int, m.group("version").split("."))) for m in found]
        self.assertEqual(keys, sorted(keys, reverse=True))

    def test_section_stops_at_next_heading(self):
        text = "## [1.0.1] - 2026-01-02\n\nb\n\n## [1.0.0] - 2026-01-01\n\na\n"
        self.assertEqual(release.section(text, "1.0.1"), "b")
        self.assertEqual(release.section(text, "1.0.0"), "a")
        self.assertIsNone(release.section(text, "9.9.9"))

    def test_release_workflow_tag_check_matches(self):
        self.assertEqual(release.main(["release.py", "--check", f"v{VERSION}"]), 0)
        self.assertEqual(release.main(["release.py", "--check", "v0.0.0"]), 1)


if __name__ == "__main__":
    unittest.main()
