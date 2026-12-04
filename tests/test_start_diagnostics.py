"""A failed start must explain itself (page, chip tooltip and backend.log), without secrets."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from backend import voice_session as vs
from backend.providers.gemini import GeminiProvider
from backend.settings import Settings
from tests.fakes import FakeConnector, FakeGateway, FakePage, FakeSocket, slot

KEY = "AIzaSyTESTKEY0123456789abcdefghij"


class _Rcvd:
    code = 1007
    reason = "API key not valid. Please pass a valid API key."


class FakeClosed(Exception):
    rcvd = _Rcvd()


class DescribeTests(unittest.TestCase):
    def test_vendor_close_code_and_reason_are_kept(self):
        self.assertEqual(vs.describe_exc(FakeClosed()), "FakeClosed 1007 API key not valid. Please pass a valid API key.")

    def test_plain_exceptions_keep_their_message_but_credentials_are_scrubbed(self):
        out = vs.describe_exc(ConnectionError("gemini: no setupComplete (close 1008 policy)"))
        self.assertIn("close 1008 policy", out)
        out = vs.describe_exc(RuntimeError("upstream said Bearer abcdefghijklmnop1234 and " + KEY))
        self.assertNotIn(KEY, out)
        self.assertNotIn("abcdefghijklmnop1234", out)


class ClosingSocket(FakeSocket):
    close_code = 1007
    close_reason = "Request contains an invalid argument."


class GeminiCloseReasonTests(unittest.IsolatedAsyncioTestCase):
    async def test_refused_setup_reports_the_vendor_close_reason(self):
        s = ClosingSocket()
        await s.close()
        p = GeminiProvider(api_key=KEY, connector=FakeConnector(s), instructions_for=lambda lang: "i", tools=[])
        with self.assertRaises(ConnectionError) as cm:
            await p.connect()
        self.assertIn("1007", str(cm.exception))
        self.assertIn("invalid argument", str(cm.exception))
        self.assertNotIn(KEY, str(cm.exception))


class StartLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name))
        self.settings.set_key("gemini", KEY)
        self.settings.update_config({"provider": "gemini"})
        self.page = FakePage()

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_connect_failure_from_the_chip_is_logged_and_shown_with_the_reason(self):
        sock = ClosingSocket()
        await sock.close()

        def factory(name, **kw):
            return GeminiProvider(api_key=kw["api_key"], connector=FakeConnector(sock), instructions_for=kw["instructions_for"],
                                  tools=kw["tools"], language=kw["language"], voice=kw["voice"])

        s = vs.VoiceSession(page=self.page, settings=self.settings, gateway=FakeGateway([slot("chat-176", "New")]),
                            provider_factory=factory, tick_seconds=3600)
        with self.assertLogs("voice-mode", level="INFO") as cm:
            await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-176"})
        logs = "\n".join(cm.output)
        self.assertIn("voice start failed: provider=gemini focused=True", logs)
        self.assertIn("1007", logs)
        self.assertNotIn(KEY, logs)
        err = self.page.of("error")[-1]["message"]
        self.assertIn("could not connect to gemini", err)
        self.assertIn("invalid argument", err)
        self.assertIn("invalid argument", s.chip_status()["tooltip"])
        await s.close()

    async def test_no_key_and_success_are_logged_without_transcripts(self):
        from tests.test_voice_session import ScriptedProvider
        self.settings.delete_key("gemini")
        s = vs.VoiceSession(page=self.page, settings=self.settings, gateway=FakeGateway([]),
                            provider_factory=lambda name, **kw: ScriptedProvider(), tick_seconds=3600)
        with self.assertLogs("voice-mode", level="INFO") as cm:
            await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-176"})
            self.settings.set_key("gemini", KEY)
            await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-176"})
            await s.handle_text({"t": "stop"})
        logs = "\n".join(cm.output)
        self.assertIn("voice start refused: no API key for gemini", logs)
        self.assertIn("voice started: provider=gemini focused=True", logs)
        self.assertIn("voice stopped: stopped", logs)
        self.assertNotIn(KEY, logs)
        await s.close()


if __name__ == "__main__":
    unittest.main()
