"""Static checks for the restyled Settings page (hand-written ESM, never loaded in a browser offline)."""

import re
import unittest
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "ui" / "dist"
SRC = (DIST / "settings.mjs").read_text()
HOST_TOKENS = {"text", "muted", "border", "card", "bg-elevated", "bg-hover", "accent", "accent-fg", "ok", "warn", "danger", "radius-md"}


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
                       "aria-live", "@media (max-width:560px)"):
            self.assertIn(needle, SRC, needle)

    def test_password_field_defaults_to_masked_and_key_never_rendered(self):
        self.assertIn("show ? 'text' : 'password'", SRC)
        self.assertNotIn("keys[p].value", SRC)

    def test_page_uses_settings_module(self):
        page = (DIST / "index.mjs").read_text()
        self.assertIn("from './settings.mjs?v=", page)
        self.assertNotIn("rgba(128", page)


if __name__ == "__main__":
    unittest.main()
