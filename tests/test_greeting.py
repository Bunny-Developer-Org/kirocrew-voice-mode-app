"""Spoken welcome: fixed app-authored instruction, fresh start only, skipped on barge-in, never a session prompt."""

import array
import unittest

from backend import voice_session as vs
from tests.test_voice_session import SessionBase, settle


def loud(n=1600):
    return array.array("h", [12000, -12000] * (n // 2)).tobytes()


class GreetingTests(SessionBase):
    GREETING = True

    async def test_greeting_sent_once_on_fresh_start_in_current_language(self):
        await self.start()
        sent = [t for t in self.provider.events_sent if t.startswith("[SESSION START]")]
        self.assertEqual(len(sent), 1)
        self.assertIn("en-US", sent[0])
        self.assertIn("ONE short sentence", sent[0])
        self.assertEqual(self.provider.idle_calls, 1)  # Grok needs response.create; harmless for Gemini

    async def test_language_setting_is_used(self):
        self.settings.update_config({"language": "pl-PL"})
        await self.start()
        self.assertIn("pl-PL", self.provider.events_sent[0])

    async def test_setting_off_means_no_greeting(self):
        self.settings.update_config({"greeting": False})
        await self.start()
        self.assertEqual(self.provider.events_sent, [])

    async def test_owner_speaking_first_skips_the_greeting(self):
        await self.s.handle_text({"t": "start", "provider": "gemini"})
        await self.s.handle_audio(loud())  # before the background greeting task runs
        await settle()
        self.assertEqual(self.provider.events_sent, [])

    async def test_user_transcript_before_greeting_skips_it(self):
        await self.s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:k1"})
        self.s._turns.on_user_text("hello there")
        await settle()
        self.assertEqual(self.provider.events_sent, [])

    async def test_greeting_does_not_delay_the_page_state_event(self):
        await self.s.handle_text({"t": "start", "provider": "gemini"})
        self.assertEqual(self.page.of("state")[0]["state"], "listening")  # sent before any greeting await

    async def test_greeting_never_becomes_a_session_prompt(self):
        await self.start(sessionKey="dashboard:k1")
        self.assertEqual(self.gw.sent if hasattr(self.gw, "sent") else [], [])
        self.assertEqual(self.s._turns.turns, [])  # only provider INPUT transcripts create turns; the greeting makes none

    async def test_reconnect_does_not_greet_again(self):
        await self.start()
        n = len(self.provider.events_sent)
        await self.provider.reconnect()
        await settle()
        self.assertEqual(len(self.provider.events_sent), n)

    async def test_failed_send_ends_the_session_cleanly(self):
        async def boom(text):
            raise ConnectionError("gone")
        self.provider.send_event = boom
        await self.start()
        await settle(10)
        self.assertFalse(self.s.active)

    def test_greeting_text_is_fixed_and_has_no_user_data(self):
        t = vs.greeting_text("en-US")
        self.assertTrue(t.startswith("[SESSION START]"))
        self.assertIn("Do not call any tool", t)


class SettingsTests(unittest.TestCase):
    def test_defaults_on_and_booleans_only(self):
        import tempfile
        from pathlib import Path
        from backend.settings import Settings, SettingsError
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d))
            c = s.get_config()
            self.assertTrue(c["soundCues"] and c["greeting"])
            self.assertFalse(s.update_config({"soundCues": False})["soundCues"])
            with self.assertRaises(SettingsError):
                s.update_config({"greeting": "yes"})


if __name__ == "__main__":
    unittest.main()
