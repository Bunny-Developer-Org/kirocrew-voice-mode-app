import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
M = json.loads((ROOT / "app.json").read_text())


class ManifestStaticTests(unittest.TestCase):
    def test_security_fields(self):
        self.assertEqual(M["credentialMasks"], ["secrets/"])
        self.assertIs(M["backend"]["signedPrincipal"], True)
        self.assertEqual(M["backend"]["port"], "auto")
        self.assertIs(M["defaultEnabled"], False)

    def test_permissions_are_the_planned_ones(self):
        p = M["permissions"]
        self.assertEqual(set(p), {"api", "events", "sessionApproval", "network", "storage"})
        self.assertNotIn("agentTurns", p)
        self.assertEqual(set(p["api"]), {"/apps/voice-mode/api", "/apps/voice-mode/api/*", "/api/chat", "/api/chat/slots", "/api/chat/slots/*"})

    def test_referenced_files_exist(self):
        self.assertTrue((ROOT / M["backend"]["entryPoint"]).is_file())
        self.assertTrue((ROOT / "ui" / M["ui"]["entry"]).is_file())
        for c in M["contributes"]["sessionControls"]:
            self.assertTrue((ROOT / "ui" / c["entryPoint"]).is_file())
        for f in ("capture-worklet.js", "playback-worklet.js", "voice-client.mjs"):
            self.assertTrue((ROOT / "ui" / "dist" / f).is_file(), f)

    def test_ui_imports_only_host_modules_and_siblings(self):
        for f in (ROOT / "ui" / "dist").glob("*.mjs"):
            for spec in re.findall(r"^import .* from '([^']+)'", f.read_text(), re.M):
                self.assertTrue(spec in ("react", "@kirocrew/app-sdk", "@kirocrew/app-sdk/ui") or spec.startswith("./"), f"{f.name}: {spec}")

    def test_ui_tree_holds_no_secrets_and_no_vendor_urls(self):
        # ui/ is served unauthenticated and same-origin, and the CSP blocks vendor sockets anyway.
        for f in (ROOT / "ui").rglob("*"):
            if f.is_file():
                text = f.read_text()
                self.assertNotRegex(text, r"AIza[0-9A-Za-z_\-]{20,}|xai-[0-9A-Za-z]{16,}")
                self.assertNotIn("wss://", text)
                self.assertNotIn("api.x.ai", text)

    def test_page_code_never_calls_chat_routes_directly(self):
        # permissions.api also scopes the page client; only the backend may reach /api/chat (click gate).
        for f in (ROOT / "ui").rglob("*"):
            if f.is_file():
                self.assertNotIn("/api/chat", f.read_text(), f.name)

    def test_page_releases_the_mic_when_the_backend_closes_the_session(self):
        src = (ROOT / "ui" / "dist" / "voice-client.mjs").read_text()
        self.assertRegex(src, r"msg\.t === 'closed'\) \{ this\.stopMic\(\)")

    def test_confirm_button_is_delayed_and_not_cleared_optimistically(self):
        src = (ROOT / "ui" / "dist" / "index.mjs").read_text()
        self.assertIn("1500", src)
        self.assertIn("disabled: !armed", src)
        self.assertNotIn("client.confirm(state.pending, ev.nativeEvent)) dispatch", src)

    def test_confirm_requires_a_trusted_click(self):
        src = (ROOT / "ui" / "dist" / "voice-client.mjs").read_text()
        self.assertIn("event.isTrusted !== true", src)


class ManifestPlatformTests(unittest.TestCase):
    def test_validates_with_installed_platform(self):
        if os.environ.get("VOICE_MODE_PARITY") != "1":
            self.skipTest("set VOICE_MODE_PARITY=1 to validate against the installed kiro_crew")
        try:
            from kiro_crew.apps.manifest import AppManifest
        except Exception:
            self.skipTest("kiro_crew not importable here")
        errors = AppManifest.from_dict(M).validate(ROOT)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
