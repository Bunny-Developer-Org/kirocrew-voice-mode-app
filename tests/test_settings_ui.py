"""Static checks for the restyled Settings page (hand-written ESM, never loaded in a browser offline)."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "ui" / "dist"
SRC = (DIST / "settings.mjs").read_text()
# Tokens defined by the installed KiroCrew dashboard stylesheet (first-load-shared-*.css), checked 2026-12-07.
HOST_TOKENS = {"text", "text-strong", "muted", "border", "border-strong", "card", "bg-elevated", "bg-hover", "accent", "accent-fg",
               "ok", "ok-text", "ok-subtle", "warn", "warn-subtle", "danger", "danger-text", "danger-subtle", "radius-md"}


class SettingsUiTests(unittest.TestCase):
    def test_only_known_host_tokens_and_every_use_has_a_fallback(self):
        used = set(re.findall(r"var\(--([a-z-]+)", SRC))
        self.assertTrue(used <= HOST_TOKENS, used - HOST_TOKENS)
        self.assertEqual(len(re.findall(r"var\(--[a-z-]+\)", SRC)), 0, "token without fallback")

    def test_no_colour_outside_var_fallbacks(self):
        stripped = re.sub(r"var\(--[a-z-]+,[^)]*(?:\([^)]*\))?[^)]*\)", "", SRC)
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", stripped), [])

    def test_every_setting_and_call_is_kept(self):
        for needle in ("provider", "geminiTier", "audioOutput", "language", "transcriptionLanguages", "followSpokenLanguage",
                       "confirmBeforeSending", "allowOtherSessions", "soundCues", "greeting", "idleMinutes", "dailyCapMinutes", "voice",
                       "${apiBase}/settings`", "${apiBase}/settings/keys`", "${apiBase}/settings/keys/${provider}`",
                       "${apiBase}/diag`", "${apiBase}/usage`"):
            self.assertIn(needle, SRC, needle)

    def test_sections_badges_show_hide_and_accessibility(self):
        for needle in ("Provider and keys", "'Languages'", "'Audio'", "'Behavior'", "'Diagnostics'", "Usage per model (estimate)",
                       "Not set", "Saved …", "'Hide' : 'Show'", "'aria-pressed'", "htmlFor", "focus-visible", "role: 'alert'",
                       "aria-live", "@media (max-width:560px)", "role: 'switch'", "role: 'radiogroup'", "Getting started"):
            self.assertIn(needle, SRC, needle)

    def test_password_field_defaults_to_masked_and_key_never_rendered(self):
        self.assertIn("show ? 'text' : 'password'", SRC)
        self.assertNotIn("keys[p].value", SRC)

    def test_page_uses_settings_module(self):
        page = (DIST / "index.mjs").read_text()
        self.assertIn("from './settings.mjs?v=", page)
        self.assertNotIn("rgba(128", page)


# Contrast of the token pairs the page uses, from the host stylesheet's default dark and light themes (values read from
# first-load-shared-DwLN2QZW.css on 2026-12-07). WCAG AA needs 4.5:1 for text.
THEMES = {
    "dark": {"card": "181b22", "bg-hover": "262a35", "text": "e4e4e7", "muted": "909098", "accent": "00d492", "accent-fg": "000000", "text-strong": "fafafa"},
    "light": {"card": "ffffff", "bg-hover": "f0f0f0", "text": "3f3f46", "muted": "6d6d75", "accent": "047558", "accent-fg": "ffffff", "text-strong": "18181b"},
}


def _lum(hex6):
    c = [int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


ROOT = DIST.parent.parent


@unittest.skipUnless(shutil.which("node"), "node not installed")
class SettingsLayoutNodeTests(unittest.TestCase):
    def test_real_module_renders_rows_switches_and_segments(self):
        r = subprocess.run(["node", "--no-deprecation", "--import", str(ROOT / "tests" / "node_stubs" / "register.mjs"),
                            str(ROOT / "tests" / "settings_layout_check.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("settings layout checks ok", r.stdout)


class ContrastTests(unittest.TestCase):
    def test_text_pairs_meet_aa_in_light_and_dark(self):
        pairs = [("text", "card"), ("muted", "card"), ("text-strong", "card"), ("text", "bg-hover"),
                 ("accent-fg", "accent")]
        for theme, t in THEMES.items():
            for fg, bg in pairs:
                self.assertGreaterEqual(contrast(t[fg], t[bg]), 4.5, f"{theme}: {fg} on {bg}")

    def test_css_uses_only_those_pairs_for_button_states(self):
        css = re.search(r"export const CSS = `(.*?)`", SRC, re.S).group(1)
        # hover/active/focus of a plain button: --text on --bg-hover; of the active tab: accent-fg on accent
        self.assertRegex(css, r"\.vm-btn:hover:not\(:disabled\)\{background:var\(--bg-hover,[^;]*;[^}]*color:var\(--text,")
        self.assertRegex(css, r"\.vm-btn\.primary:hover:not\(:disabled\)[^{]*\{background:var\(--accent,[^;]*;color:var\(--accent-fg,")
        self.assertRegex(css, r"\.vm-segb:hover:not\(\.on\)\{background:var\(--bg-elevated,[^;]*;color:var\(--text,")


if __name__ == "__main__":
    unittest.main()
