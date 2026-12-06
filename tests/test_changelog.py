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
        # An undated `## [Unreleased]` may come first; the newest DATED section is the app.json version.
        found = [m for m in (release.HEADING_RE.match(l) for l in TEXT.splitlines()) if m]
        dated = [m for m in found if m.group("version") != "Unreleased"]
        self.assertEqual(dated[0].group("version"), VERSION)
        unreleased = [i for i, m in enumerate(found) if m.group("version") == "Unreleased"]
        self.assertIn(unreleased, ([], [0]), "[Unreleased] only once, as the first section")
        if unreleased:
            self.assertIsNone(found[0].group("date"), "[Unreleased] has no date")

    def test_headings_are_dated_semver_newest_first(self):
        found = [m for m in (release.HEADING_RE.match(l) for l in TEXT.splitlines()) if m and m.group("version") != "Unreleased"]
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
        import io
        from contextlib import redirect_stderr
        with redirect_stderr(io.StringIO()):
            self.assertEqual(release.main(["release.py", "--check", "v0.0.0"]), 1)
        # This tree: releasable only when [Unreleased] is empty and the build is not a dev build.
        build = re.search(r"export const BUILD = '([^']*)'", (ROOT / "ui" / "dist" / "build.mjs").read_text()).group(1)
        pending = bool(release.section(TEXT, "Unreleased")) or "+dev." in build
        self.assertEqual(release.check(f"v{VERSION}") is not None, pending)


class ReleaseFlowTests(unittest.TestCase):
    """The real release.check / promote_unreleased on throwaway trees."""

    def tree(self, changelog, build):
        import tempfile
        d = Path(tempfile.mkdtemp())
        (d / "ui" / "dist").mkdir(parents=True)
        (d / "app.json").write_text(json.dumps({"version": "1.2.3"}))
        (d / "CHANGELOG.md").write_text(changelog)
        (d / "ui" / "dist" / "build.mjs").write_text(f"export const BUILD = '{build}'\n")
        return d

    DONE = "# Changelog\n\n## [1.2.3] - 2026-01-01\n\nShipped.\n"

    def test_clean_release_passes(self):
        self.assertIsNone(release.check("v1.2.3", self.tree(self.DONE, "1.2.3-20260101.1")))
        self.assertIsNone(release.check("v1.2.3", self.tree("# C\n\n## [Unreleased]\n\n" + self.DONE[12:], "1.2.3-20260101.1")))

    def test_dev_build_or_pending_unreleased_blocks_the_tag(self):
        self.assertIn("dev build", release.check("v1.2.3", self.tree(self.DONE, "1.2.3+dev.20260102.1")))
        pending = "# C\n\n## [Unreleased]\n\n- a fix\n\n" + self.DONE[12:]
        self.assertIn("[Unreleased]", release.check("v1.2.3", self.tree(pending, "1.2.3-20260101.1")))

    def test_promote_unreleased(self):
        text = "# C\n\n## [Unreleased]\n\n### Fixes\n\n- a fix\n\n## [1.2.3] - 2026-01-01\n\nShipped.\n"
        out = release.promote_unreleased(text, "1.2.4", "2026-02-02")
        self.assertEqual(release.section(out, "1.2.4"), "### Fixes\n\n- a fix")
        self.assertEqual(release.section(out, "Unreleased"), "")
        self.assertIn("## [Unreleased]\n\n## [1.2.4] - 2026-02-02\n", out)
        self.assertIsNone(release.promote_unreleased("# C\n\n## [Unreleased]\n\n## [1.2.3] - 2026-01-01\n", "1.2.4", "d"))
        self.assertIsNone(release.promote_unreleased(self.DONE, "1.2.4", "d"))


if __name__ == "__main__":
    unittest.main()
