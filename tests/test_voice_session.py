import asyncio
import tempfile
import unittest
from pathlib import Path

from backend import voice_session as vs
from backend.providers import base as pb
from backend.settings import Settings
from backend.providers.gemini import GeminiProvider
from tests.fakes import FakeConnectionClosed, FakeConnector, FakeGateway, FakePage, FakeSocket, slot

KEY = "AIzaSyTESTKEY0123456789abcdefghij"


class ScriptedProvider(pb.Provider):
    name = "scripted"

    def __init__(self, **kw):
        self.kw = kw
        self.audio: list[bytes] = []
        self.results: list[tuple] = []
        self.langs: list[str] = []
        self.idle_calls = 0
        self.closed = False
        self.reconnected = 0
        self.q: asyncio.Queue = asyncio.Queue()
        self.fail_connect = False
        self.events_sent: list[str] = []

    async def connect(self):
        if self.fail_connect:
            raise ConnectionError("boom Bearer secret-token-value")

    async def send_audio(self, pcm):
        self.audio.append(pcm)

    async def send_tool_result(self, call_id, name, result, *, scheduling=None):
        self.results.append((call_id, name, result, scheduling))

    async def update_language(self, bcp47):
        self.langs.append(bcp47)
        return "context_update"

    async def send_event(self, text):
        self.events_sent.append(text)

    async def playback_idle(self):
        self.idle_calls += 1

    async def reconnect(self):
        self.reconnected += 1

    async def events(self):
        while True:
            ev = await self.q.get()
            yield ev
            if isinstance(ev, pb.Closed):
                return

    async def close(self):
        self.closed = True
        self.q.put_nowait(pb.Closed())


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


async def settle(n=5):
    for _ in range(n):
        await asyncio.sleep(0)


class SessionBase(unittest.IsolatedAsyncioTestCase):
    GREETING = False  # the greeting has its own tests (test_greeting.py)

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name))
        self.settings.set_key("gemini", KEY)
        self.settings.update_config({"greeting": self.GREETING})
        self.page = FakePage()
        self.gw = FakeGateway([slot("k1", "Alpha", last=1), slot("k2", "Beta", last=2)], {"k2": {"last_assistant": "done"}})
        self.provider = ScriptedProvider()
        self.clock = Clock()
        vs.PLAYBACK_FALLBACK_SECONDS = 0.01
        self.s = vs.VoiceSession(page=self.page, settings=self.settings, gateway=self.gw,
                                 provider_factory=lambda name, **kw: self.provider, tick_seconds=3600, clock=self.clock)

    async def asyncTearDown(self):
        await self.s.close()
        self.tmp.cleanup()

    async def start(self, **kw):
        await self.s.handle_text({"t": "start", "provider": "gemini", **kw})
        await settle()


class LifecycleTests(SessionBase):
    async def test_start_without_key(self):
        self.settings.delete_key("gemini")
        await self.start()
        self.assertIn("no API key", self.page.of("error")[0]["message"])
        self.assertFalse(self.s.active)

    async def test_connect_failure_message_has_no_secret(self):
        self.provider.fail_connect = True
        await self.start()
        msg = self.page.of("error")[0]["message"]
        self.assertNotIn("secret-token-value", msg)
        self.assertNotIn(KEY, msg)
        self.assertTrue(self.provider.closed)

    async def test_audio_forwarded_and_bad_frames_dropped(self):
        await self.start()
        await self.s.handle_audio(b"\x00\x01" * 1600)
        await self.s.handle_audio(b"\x00" * 3)          # odd length
        await self.s.handle_audio(b"\x00" * 20000)      # oversize
        self.assertEqual(len(self.provider.audio), 1)

    async def test_audio_before_start_is_dropped(self):
        await self.s.handle_audio(b"\x00\x01" * 1600)
        self.assertEqual(self.provider.audio, [])

    async def test_provider_audio_and_transcripts_reach_page(self):
        await self.start()
        self.provider.q.put_nowait(pb.AudioOut(b"\x01\x02"))
        self.provider.q.put_nowait(pb.Transcript("assistant", "hi", cumulative=False))
        self.provider.q.put_nowait(pb.Interrupted())
        await settle()
        self.assertEqual(self.page.bytes, [b"\x01\x02"])
        self.assertEqual(self.page.of("transcript")[0]["text"], "hi")
        self.assertEqual(len(self.page.of("interrupted")), 1)

    async def test_goaway_reconnects(self):
        await self.start()
        self.provider.q.put_nowait(pb.GoAway("30s"))
        await settle()
        self.assertEqual(self.provider.reconnected, 1)

    async def test_stop_closes_provider_and_reports(self):
        await self.start()
        await self.s.handle_text({"t": "stop"})
        self.assertTrue(self.provider.closed)
        self.assertEqual(self.page.of("closed")[-1]["reason"], "stopped")
        self.assertFalse(self.s.active)

    async def test_provider_closing_by_itself_stops_session(self):
        await self.start()
        self.provider.q.put_nowait(pb.Closed())
        await settle(10)
        self.assertFalse(self.s.active)
        self.assertEqual(self.page.of("closed")[-1]["reason"], "provider_closed")

    async def test_unknown_page_messages_are_ignored(self):
        await self.start()
        for m in ({"t": "approve", "id": 1}, {"t": "tool", "name": "send_instruction"}, {"t": 5}, {}):
            await self.s.handle_text(m)
        self.assertEqual(self.gw.sent, [])
        self.assertEqual(self.provider.results, [])

    async def test_idle_auto_off_and_daily_cap(self):
        await self.start()
        self.clock.t += 3 * 60 + 1
        await self.s.tick()
        self.assertEqual(self.page.of("closed")[-1]["reason"], "idle")
        # usage was counted
        self.assertAlmostEqual(self.settings.minutes_today(), 3.0, delta=0.1)

    async def test_daily_cap_blocks_start_and_stops_running_session(self):
        self.settings.update_config({"dailyCapMinutes": 1, "idleMinutes": 30})
        await self.start()
        self.clock.t += 61
        await self.s.tick()
        self.assertEqual(self.page.of("closed")[-1]["reason"], "daily_cap")
        await self.start()
        self.assertIn("daily minute cap", self.page.of("error")[-1]["message"])

    async def test_activity_resets_idle_clock(self):
        await self.start()
        self.clock.t += 150
        self.provider.q.put_nowait(pb.Transcript("user", "hi"))
        await settle()
        self.clock.t += 150
        await self.s.tick()
        self.assertTrue(self.s.active)

    async def test_owner_speech_resets_idle_clock_even_without_a_transcript(self):
        await self.start()
        self.clock.t += 150
        await self.s.handle_audio(b"\x10\x27" * 1600)  # loud enough to count as the owner speaking
        self.clock.t += 150
        await self.s.tick()
        self.assertTrue(self.s.active, "the owner was speaking 150 s into the idle window")

    async def test_half_duplex_mutes_uplink_while_assistant_speaks(self):
        self.settings.update_config({"audioOutput": "speakers"})
        await self.start(halfDuplex=True)
        self.provider.q.put_nowait(pb.AudioOut(b"\x00\x00"))
        await settle()
        await self.s.handle_audio(b"\x00\x01" * 1600)
        self.assertEqual(self.provider.audio, [])
        await self.s.handle_text({"t": "ptt", "down": True})
        await self.s.handle_audio(b"\x00\x01" * 1600)
        self.assertEqual(len(self.provider.audio), 1)
        await self.s.handle_text({"t": "ptt", "down": False})
        await self.s.handle_text({"t": "playback", "idle": True})
        await self.s.handle_audio(b"\x00\x01" * 1600)
        self.assertEqual(len(self.provider.audio), 2)
        self.assertGreaterEqual(self.provider.idle_calls, 1)


class WatchdogLoopTests(SessionBase):
    """The real _watchdog loop, not tick() called by hand (S2)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.s._tick_seconds = 0.01

    async def wait_closed(self, n=1):
        for _ in range(200):
            if len(self.page.of("closed")) >= n:
                return
            await asyncio.sleep(0.01)
        self.fail("session never closed")

    async def test_watchdog_exits_after_an_idle_stop(self):
        await self.start()
        watch = self.s._watch
        self.assertIsNotNone(watch)
        self.clock.t += 3 * 60 + 1
        await self.wait_closed()
        self.assertEqual(self.page.of("closed")[-1]["reason"], "idle")
        await asyncio.sleep(0.05)
        self.assertTrue(watch.done(), "watchdog must not outlive the session")
        self.assertIsNone(self.s._watch)
        n = len(self.page.of("meter"))
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.page.of("meter")), n, "no ticks after the stop")

    async def test_restart_after_idle_has_exactly_one_live_watchdog(self):
        await self.start()
        first = self.s._watch
        self.clock.t += 3 * 60 + 1
        await self.wait_closed()
        self.provider = ScriptedProvider()
        self.clock.t += 1
        await self.start()
        second = self.s._watch
        self.assertIsNot(first, second)
        self.assertTrue(first.done())
        await self.s.handle_text({"t": "stop"})
        await asyncio.sleep(0.05)
        self.assertTrue(second.done())

    async def test_daily_cap_stop_also_ends_the_watchdog(self):
        self.settings.update_config({"dailyCapMinutes": 1, "idleMinutes": 30})
        await self.start()
        watch = self.s._watch
        self.clock.t += 61
        await self.wait_closed()
        await asyncio.sleep(0.05)
        self.assertEqual(self.page.of("closed")[-1]["reason"], "daily_cap")
        self.assertTrue(watch.done())


class RealProviderFailureTests(unittest.IsolatedAsyncioTestCase):
    """A vendor socket that raises something that is NOT a ConnectionError (S3)."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name))
        self.settings.set_key("gemini", KEY)
        self.page = FakePage()
        self.gw = FakeGateway([slot("k2", "Beta", last=2)], {"k2": {"last_assistant": "done"}})
        self.sock = FakeSocket([{"setupComplete": {}}])
        conn = FakeConnector(self.sock)
        self.s = vs.VoiceSession(
            page=self.page, settings=self.settings, gateway=self.gw, tick_seconds=3600,
            provider_factory=lambda name, **kw: GeminiProvider(api_key=kw["api_key"], connector=conn, instructions_for=kw["instructions_for"],
                                                              tools=kw["tools"], language=kw["language"], voice=kw["voice"]))
        vs.PLAYBACK_FALLBACK_SECONDS = 0.01

    async def asyncTearDown(self):
        await self.s.close()
        self.tmp.cleanup()

    async def test_uplink_failure_is_reported_once_and_does_not_raise(self):
        await self.s.handle_text({"t": "start", "provider": "gemini"})
        await settle()
        self.sock.fail_send = FakeConnectionClosed("1011 internal error")
        for _ in range(5):
            await self.s.handle_audio(b"\x00\x01" * 1600)  # must not raise into the page socket loop
        await settle(20)
        errors = [e for e in self.page.of("error") if "voice connection failed" in e["message"]]
        self.assertEqual(len(errors), 1, "reported once")
        self.assertEqual(self.page.of("closed")[-1]["reason"], "provider_closed")
        self.assertFalse(self.s.active)

    async def test_tool_result_send_failure_ends_session_cleanly(self):
        await self.s.handle_text({"t": "start", "provider": "gemini"})
        await settle()
        self.sock.feed({"toolCall": {"functionCalls": [{"id": "c1", "name": "list_sessions", "args": {}}]}})
        await settle()
        self.sock.fail_send = FakeConnectionClosed("gone")
        self.sock.feed({"toolCall": {"functionCalls": [{"id": "c2", "name": "list_sessions", "args": {}}]}})
        await settle(30)
        await asyncio.sleep(0.05)
        self.assertTrue(any("voice connection failed" in e["message"] for e in self.page.of("error")))
        self.assertFalse(self.s.active)
        self.assertEqual(self.gw.sent, [])


class ToolFlowTests(SessionBase):
    async def test_speaking_assistant_delays_continue_until_page_reports_idle(self):
        vs.PLAYBACK_FALLBACK_SECONDS = 0.3
        await self.start()
        self.provider.q.put_nowait(pb.AudioOut(b"\x00\x00"))
        await settle()
        self.provider.q.put_nowait(pb.ToolCall("c1", "get_status", {"session": "beta"}))
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.provider.results), 1)
        self.assertEqual(self.provider.idle_calls, 0, "must not continue while audio is playing")
        await self.s.handle_text({"t": "playback", "idle": True})
        self.assertEqual(self.provider.idle_calls, 1)
        await asyncio.sleep(0.4)
        self.assertEqual(self.provider.idle_calls, 2, "backstop timer fires too (idempotent in the provider)")

    async def test_goaway_announces_reconnecting_then_listening(self):
        await self.start()
        self.provider.q.put_nowait(pb.GoAway("30s"))
        await settle()
        states = [m["state"] for m in self.page.of("state")]
        self.assertEqual(states[-2:], ["reconnecting", "listening"])

    async def test_background_tasks_are_kept_and_released(self):
        await self.start()
        await self.call("stop_listening", {}, cid="c9")
        await settle(10)
        self.assertEqual(self.s._bg, set())
        self.assertFalse(self.s.active)


    async def call(self, name, args, cid="c1"):
        self.provider.q.put_nowait(pb.ToolCall(cid, name, args))
        await settle(10)
        await asyncio.sleep(0.03)

    async def test_read_tool_result_goes_back_with_scheduling(self):
        await self.start()
        await self.call("get_status", {"session": "beta"})
        cid, name, result, sched = self.provider.results[0]
        self.assertEqual((cid, name, sched), ("c1", "get_status", "WHEN_IDLE"))
        self.assertIn("done", result["last_assistant"])
        self.assertGreaterEqual(self.provider.idle_calls, 1, "fallback timer releases the continue")

    async def test_send_flow_needs_page_confirm_with_nonce(self):
        await self.start()
        await self.call("send_instruction", {"session": "beta", "text": "go"})
        pend = self.page.of("pending")[0]
        self.assertEqual(self.gw.sent, [])
        self.assertNotIn(pend["nonce"], str(self.provider.results))
        await self.s.handle_text({"t": "confirm", "pendingId": pend["pendingId"], "nonce": "guess"})
        self.assertEqual(self.gw.sent, [])
        self.assertIn("confirm refused", self.page.of("error")[-1]["message"])
        await self.s.handle_text({"t": "confirm", "pendingId": pend["pendingId"], "nonce": pend["nonce"]})
        self.assertEqual(self.gw.sent, [("k2", "go")])
        self.assertEqual(len(self.page.of("sent")), 1)

    async def test_model_tools_set_language_and_stop(self):
        await self.start()
        await self.call("set_language", {"bcp47": "pl-PL"})
        self.assertEqual(self.provider.langs, ["pl-PL"])
        await self.call("stop_listening", {}, cid="c2")
        await settle(10)
        self.assertEqual(self.page.of("closed")[-1]["reason"], "model_requested")

    async def test_tool_cancellation_drops_result(self):
        await self.start()
        orig = self.gw.list_slots

        async def slow():
            await asyncio.sleep(0.2)
            return await orig()

        self.gw.list_slots = slow
        self.provider.q.put_nowait(pb.ToolCall("c5", "list_sessions", {}))
        await settle()
        self.provider.q.put_nowait(pb.ToolCancel(["c5"]))
        await asyncio.sleep(0.3)
        self.assertEqual(self.provider.results, [])

    async def test_pending_is_rejected_when_session_stops(self):
        await self.start()
        await self.call("send_instruction", {"session": "beta", "text": "go"})
        await self.s.handle_text({"t": "stop"})
        self.assertEqual(self.page.of("pending_cleared")[-1]["reason"], "rejected")
        self.assertEqual(self.gw.sent, [])


class TestModeTests(SessionBase):
    async def test_tone_frames_shape(self):
        frames = vs.tone_frames()
        self.assertEqual(len(frames), 15)
        self.assertTrue(all(len(f) == 4800 for f in frames))
        self.assertTrue(any(f.strip(b"\x00") for f in frames))

    async def test_test_mode_counts_and_plays_tone_without_key_or_provider(self):
        self.settings.delete_key("gemini")
        await self.s.handle_text({"t": "start", "provider": "test"})
        for _ in range(10):
            await self.s.handle_audio(b"\x00\x01" * 1600)
        self.assertEqual(self.page.of("echo")[0]["bytes"], 32000)
        await self.s.handle_text({"t": "tone"})
        self.assertEqual(len(self.page.bytes), 15)
        self.assertIsNone(self.provider.kw.get("api_key"))
        self.assertEqual(self.settings.minutes_today(), 0.0)


if __name__ == "__main__":
    unittest.main()
