"""Discover store metadata in app.json: field limits from https://kiro.dev/docs/crew/apps/manifest/ (tags, highlights
max 10, screenshots PNG/JPG max 5, heroImage 1200x675, iconPath square PNG >= 256) and the summary rule (the first
sentence of the description is the card summary, under 200 characters)."""

import json
import re
import struct
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
M = json.loads((ROOT / "app.json").read_text())


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a PNG"
    return struct.unpack(">II", head[16:24])


def tracked() -> set[str]:
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=ROOT)
    return set(out.stdout.split()) if out.returncode == 0 else set()


class StoreMetadataTests(unittest.TestCase):
    def test_description_first_sentence_is_a_card_summary(self):
        first = re.split(r"(?<=[.!?])\s", M["description"], maxsplit=1)[0]
        self.assertLess(len(first), 200)
        self.assertTrue(first.endswith("."))
        self.assertGreater(len(M["description"]), len(first), "the rest follows the summary")

    def test_display_name(self):
        self.assertEqual(M["displayName"], "Voice Mode")

    def test_tags(self):
        tags = M["tags"]
        self.assertTrue(1 <= len(tags) <= 10)
        for t in tags:
            self.assertRegex(t, r"^[a-z0-9][a-z0-9-]{0,23}$")
        self.assertEqual(len(tags), len(set(tags)))

    def test_highlights(self):
        hl = M["highlights"]
        self.assertTrue(1 <= len(hl) <= 10)
        for h in hl:
            self.assertTrue(0 < len(h) <= 120, h)

    def test_screenshots_exist_are_png_or_jpg_about_1200_wide(self):
        shots = M["screenshots"]
        self.assertTrue(1 <= len(shots) <= 5)
        for s in shots:
            self.assertFalse(s.startswith("/"), "repo-relative")
            self.assertTrue(s.startswith("assets/screenshots/"))
            self.assertRegex(s, r"\.(png|jpe?g)$")
            w, _h = png_size(ROOT / s)
            self.assertEqual(w, 1200, s)

    def test_hero_images_are_1200x675(self):
        for key in ("heroImage", "heroImageDark"):
            self.assertEqual(png_size(ROOT / M[key]), (1200, 675), key)

    def test_icon_square_at_least_256(self):
        w, h = png_size(ROOT / M["iconPath"])
        self.assertEqual(w, h)
        self.assertGreaterEqual(w, 256)

    def test_every_referenced_asset_is_committed(self):
        files = tracked()
        if not files:
            self.skipTest("not a git checkout")
        for p in [M["iconPath"], M["heroImage"], M["heroImageDark"], *M["screenshots"]]:
            self.assertIn(p, files, f"{p} must be committed")

    def test_repo_name(self):
        self.assertEqual(M["repo"], "kirocrew-voice-mode-app")


if __name__ == "__main__":
    unittest.main()
