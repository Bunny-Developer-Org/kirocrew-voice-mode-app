"""Chip refresh evidence in backend.log, and the Gemini input-transcription language hint."""

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from backend import main
from backend import voice_session as vs
from backend.providers.gemini import GeminiProvider
from backend.settings import Settings, SettingsError
from tests.fakes import FakeConnector, FakeGateway, FakePage, FakeSocket, slot
from tests.test_http import GW, SECRET, signed
from tests.test_voice_session import KEY, ScriptedProvider, settle


class StatusReadLogTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "d")
        self.settings.set_key("gemini", KEY)
        self.ctx = main.Ctx(settings=self.settings, secret=SECRET, gateway_origin=GW, port=8123)
        self.client = TestClient(TestServer(main.make_app(self.ctx)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def get(self, q):
        t = "/api/status?" + q
        return await (await self.client.get(t, headers=signed("GET", t, principal=False))).json()

    async def test_each_change_of_the_read_is_logged_once_with_both_keys(self):
        s = vs.VoiceSession(page=FakePage(), settings=self.settings, gateway=FakeGateway([slot("chat-176", "W")]),
                            provider_factory=lambda name, **kw: ScriptedProvider(), tick_seconds=3600)
        await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-176"})
        self.ctx.current = self.ctx.last_session = s
        with self.assertLogs("voice-mode", level="INFO") as cm:
            a = await self.get("session_key=dashboard:chat-176&folder_id=f&folder_name=Groover")
            await self.get("session_key=dashboard:chat-176&folder_id=f&folder_name=Groover")
            b = await self.get("session_key=dashboard:chat-999")
        lines = [l for l in cm.output if "chip status read" in l]
        self.assertEqual(len(lines), 2, "a repeated identical read is not logged again")
        self.assertIn("asked=...chat-176 focus=...chat-176 -> listening", lines[0])
        self.assertIn("asked=...chat-999 focus=...chat-176 -> idle", lines[1])
        self.assertEqual((a["state"], a["detail"]), ("ok", "listening"))
        self.assertEqual(b["state"], "none")
        await s.close()


class PageDiagTests(unittest.IsolatedAsyncioTestCase):
    async def test_page_diag_is_logged_without_user_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = vs.VoiceSession(page=FakePage(), settings=Settings(Path(tmp)), gateway=FakeGateway([]),
                                provider_factory=lambda name, **kw: ScriptedProvider(), tick_seconds=3600)
            with self.assertLogs("voice-mode", level="INFO") as cm:
                await s.handle_text({"t": "diag", "qc": False, "refreshes": 0, "err": "No QueryClient set"})
                await s.handle_text({"t": "diag", "qc": True, "host": True, "refreshes": 3})
            self.assertIn("chip diag: appQueryClient=False hostRefresh=False refreshes=0 err=No QueryClient set", cm.output[0])
            self.assertIn("chip diag: appQueryClient=True hostRefresh=True refreshes=3", cm.output[1])


class GeminiLanguageHintTests(unittest.IsolatedAsyncioTestCase):
    async def setup_of(self, **kw):
        sock = FakeSocket([{"setupComplete": {}}])
        p = GeminiProvider(api_key=KEY, connector=FakeConnector(sock), instructions_for=lambda lang: "i", tools=[], **kw)
        await p.connect()
        return p, sock, sock.sent_json()[0]["setup"]

    async def test_input_transcription_gets_the_default_language_first_then_the_owners_others(self):
        _, _, setup = await self.setup_of(language="en-US", transcription_languages=["pl-PL"])
        self.assertEqual(setup["inputAudioTranscription"], {"languageCodes": ["en-US", "pl-PL"]})
        self.assertEqual(setup["generationConfig"]["speechConfig"]["languageCode"], "en-US")

    async def test_duplicates_are_dropped_and_the_list_is_capped(self):
        _, _, setup = await self.setup_of(language="pl-PL", transcription_languages=["pl-PL", "en-US", "de-DE", "fr-FR", "es-ES"])
        self.assertEqual(setup["inputAudioTranscription"]["languageCodes"], ["pl-PL", "en-US", "de-DE", "fr-FR"])

    async def test_a_language_switch_by_reconnect_puts_the_new_language_first(self):
        sock1 = FakeSocket([{"setupComplete": {}}])
        sock2 = FakeSocket([{"setupComplete": {}}])
        p = GeminiProvider(api_key=KEY, connector=FakeConnector(sock1, sock2), instructions_for=lambda lang: "i", tools=[],
                           language="en-US", transcription_languages=["pl-PL"], language_method="reconnect")
        await p.connect()
        await p.update_language("pl-PL")
        self.assertEqual(sock2.sent_json()[0]["setup"]["inputAudioTranscription"]["languageCodes"], ["pl-PL"])

    async def test_session_passes_the_setting_to_the_provider(self):
        captured = {}

        def factory(name, **kw):
            captured.update(kw)
            return ScriptedProvider()

        with tempfile.TemporaryDirectory() as tmp:
            st = Settings(Path(tmp))
            st.set_key("gemini", KEY)
            s = vs.VoiceSession(page=FakePage(), settings=st, gateway=FakeGateway([]), provider_factory=factory, tick_seconds=3600)
            await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-1"})
            self.assertEqual(captured["transcription_languages"], ["pl-PL"])
            await s.close()


class TranscriptionSettingTests(unittest.TestCase):
    def test_default_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Settings(Path(tmp))
            self.assertEqual(st.get_config()["transcriptionLanguages"], ["pl-PL"])
            self.assertEqual(st.update_config({"transcriptionLanguages": ["de-DE", "de-DE"]})["transcriptionLanguages"], ["de-DE"])
            self.assertEqual(st.update_config({"transcriptionLanguages": []})["transcriptionLanguages"], [])
            for bad in ("pl-PL", ["x y"], ["a"] * 5, [1]):
                with self.assertRaises(SettingsError):
                    st.update_config({"transcriptionLanguages": bad})


if __name__ == "__main__":
    unittest.main()


class HostRefreshWiringTests(unittest.TestCase):
    """The chip re-read path: the host only re-reads the status route through the popover's onClose (host client)."""

    def test_session_control_hands_onclose_to_the_store_before_closing(self):
        src = (Path(__file__).resolve().parent.parent / "ui" / "dist" / "session-control.mjs").read_text()
        self.assertIn("store.setHostRefresh(props.onClose)", src)
        self.assertLess(src.index("store.setHostRefresh(props.onClose)"), src.index("onClose() // close the host popover"))

    def test_store_calls_host_refresh_on_every_chip_refresh(self):
        src = (Path(__file__).resolve().parent.parent / "ui" / "dist" / "voice-store.mjs").read_text()
        self.assertIn("if (!queryClient && !hostRefresh) return", src)
        self.assertIn("try { hostRefresh() }", src)
