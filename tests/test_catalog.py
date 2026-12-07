"""Settings pickers: backend validation of voiceName / outputDeviceId, migration, UI/backend list parity, and the
node run of the real ui/dist picker modules."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend import voices
from backend.settings import Settings, SettingsError

ROOT = Path(__file__).resolve().parent.parent
NODE = ["node", "--no-deprecation", "--import", str(ROOT / "tests" / "node_stubs" / "register.mjs"),
        str(ROOT / "tests" / "settings_pickers_check.mjs")]


class VoiceNameSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Settings(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        c = self.s.get_config()
        self.assertEqual(c["voiceName"], {"gemini": "", "grok": "", "openai": ""})
        self.assertEqual(c["outputDeviceId"], "")

    def test_documented_voices_are_accepted_and_canonicalised(self):
        c = self.s.update_config({"voiceName": {"gemini": "kore", "grok": "EVE"}})
        self.assertEqual(c["voiceName"], {"gemini": "Kore", "grok": "eve", "openai": ""})
        self.assertEqual(self.s.update_config({"voiceName": {"grok": ""}})["voiceName"], {"gemini": "", "grok": "", "openai": ""})
        self.assertEqual(self.s.update_config({"voiceName": {"openai": "MARIN"}})["voiceName"], {"gemini": "", "grok": "", "openai": "marin"})

    def test_unknown_voice_or_provider_is_refused(self):
        for bad in ({"gemini": "Nobody"}, {"grok": "Kore"}, {"openai": "Kore"}, {"azure": "alloy"}, "Kore", {"gemini": 3}):
            with self.assertRaises(SettingsError, msg=repr(bad)):
                self.s.update_config({"voiceName": bad})

    def test_output_device_id(self):
        dev = "a1b2" * 16
        self.assertEqual(self.s.update_config({"outputDeviceId": dev})["outputDeviceId"], dev)
        for bad in ("x y", "<script>", "a" * 300, 5):
            with self.assertRaises(SettingsError):
                self.s.update_config({"outputDeviceId": bad})

    def test_old_free_text_voice_migrates_only_where_documented(self):
        (Path(self.tmp.name) / "config.json").write_text(json.dumps({"voice": "Kore"}))
        self.assertEqual(self.s.get_config()["voiceName"], {"gemini": "Kore", "grok": "", "openai": ""})
        (Path(self.tmp.name) / "config.json").write_text(json.dumps({"voice": "eve"}))
        self.assertEqual(self.s.get_config()["voiceName"], {"gemini": "", "grok": "eve", "openai": ""})
        (Path(self.tmp.name) / "config.json").write_text(json.dumps({"voice": "Kore", "voiceName": {"gemini": "Puck"}}))
        self.assertEqual(self.s.get_config()["voiceName"], {"gemini": "Puck", "grok": "", "openai": ""}, "an explicit voiceName wins")

    def test_session_uses_the_provider_voice(self):
        src = (ROOT / "backend" / "voice_session.py").read_text()
        self.assertIn('voice=cfg["voiceName"].get(name, "")', src)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PickerNodeTests(unittest.TestCase):
    def test_real_picker_modules(self):
        r = subprocess.run(NODE, capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("settings pickers checks ok", r.stdout)

    def test_ui_lists_equal_backend_lists(self):
        r = subprocess.run(NODE + ["--dump"], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        ui = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(ui["VOICES"], {k: list(v) for k, v in voices.VOICES.items()})
        self.assertEqual(ui["LANGUAGES"], {k: list(v) for k, v in voices.LANGUAGES.items()})

    def test_backend_accepts_every_listed_language_code(self):
        s = Settings(Path(tempfile.mkdtemp()))
        for codes in voices.LANGUAGES.values():
            for code in codes:
                s.update_config({"language": code})


if __name__ == "__main__":
    unittest.main()
