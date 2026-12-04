"""Talk chip colour/state: the backend derives it, the host reads it from the status route."""

import asyncio
import json
import struct
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from backend import main
from backend import voice_session as vs
from backend.providers import base as pb
from backend.settings import Settings
from tests.fakes import FakeGateway, FakePage, slot
from tests.test_http import signed, SECRET, GW
from tests.test_voice_session import KEY, ScriptedProvider, settle

SLOT = "chat-5"
SESSION = "dashboard:" + SLOT
LOUD = struct.pack("<1600h", *([8000, -8000] * 800))
QUIET = b"\x00\x00" * 1600


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class ChipStateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name))
        self.settings.set_key("gemini", KEY)
        self.page = FakePage()
        self.gw = FakeGateway([slot(SLOT, "Work", last=1)], {SLOT: {"last_assistant": "x", "total": 2}})
        self.provider = ScriptedProvider()
        self.clock = Clock()
        self.s = vs.VoiceSession(page=self.page, settings=self.settings, gateway=self.gw,
                                 provider_factory=lambda name, **kw: self.provider, tick_seconds=3600, clock=self.clock)
        vs.PLAYBACK_FALLBACK_SECONDS = 0.01

    async def asyncTearDown(self):
        await self.s.close()
        self.tmp.cleanup()

    def chips(self):
        return [m["state"] for m in self.page.of("chip")]

    async def test_lifecycle_connecting_listening_hearing_speaking_idle(self):
        self.assertEqual(self.s.chip_status()["voice"], "idle")
        self.assertEqual(self.s.chip_status()["state"], "none")
        await self.s.handle_text({"t": "start", "provider": "gemini", "sessionKey": SESSION})
        await settle()
        self.assertEqual(self.chips()[:2], ["connecting", "listening"])
        v = self.s.chip_status()
        self.assertEqual((v["state"], v["detail"]), ("ok", "listening"))
        await self.s.handle_audio(LOUD)
        self.assertEqual(self.s.chip_status()["voice"], "hearing")
        self.clock.t += 1.0
        await self.s.handle_audio(QUIET)
        self.assertEqual(self.s.chip_status()["voice"], "listening")
        self.provider.q.put_nowait(pb.AudioOut(b"\x01\x00"))
        await settle()
        self.assertEqual((self.s.chip_status()["voice"], self.s.chip_status()["state"]), ("speaking", "ok"))
        await self.s.handle_text({"t": "playback", "idle": True})
        self.assertEqual(self.s.chip_status()["voice"], "listening")
        await self.s.handle_text({"t": "stop"})
        self.assertEqual(self.s.chip_status()["voice"], "idle")
        self.assertEqual(self.chips()[-1], "idle")
        self.assertEqual(self.chips(), [c for i, c in enumerate(self.chips()) if i == 0 or self.chips()[i - 1] != c],
                         "a chip event is sent only on a change")

    async def test_working_while_a_relay_is_outstanding_and_confirm_when_a_card_waits(self):
        await self.s.handle_text({"t": "start", "provider": "gemini", "sessionKey": SESSION})
        await settle()
        self.s._watcher._task = asyncio.get_running_loop().create_future()  # stands in for a running watcher
        await self.s.refresh_chip()
        self.assertEqual(self.s.chip_status()["detail"], "agent working")
        self.s._watcher._task.cancel()
        await self.s.broker.execute("send_instruction", {"text": "draft"})
        await self.s.refresh_chip()
        v = self.s.chip_status()
        self.assertEqual((v["voice"], v["state"], v["detail"]), ("confirm", "warn", "confirm in Voice panel"))

    async def test_connect_failure_shows_an_error_on_the_chip_with_the_concrete_reason(self):
        self.provider.fail_connect = True
        await self.s.handle_text({"t": "start", "provider": "gemini", "sessionKey": SESSION})
        await settle()
        v = self.s.chip_status()
        self.assertEqual((v["voice"], v["state"]), ("error", "warn"))
        self.assertIn("ConnectionError", v["tooltip"])
        self.assertTrue(v["detail"].startswith("error:"))
        self.assertLessEqual(len(v["detail"]), 40)
        self.clock.t += vs.ERROR_SHOWN_SECONDS + 1
        self.assertEqual(self.s.chip_status()["voice"], "idle", "an old failure fades back to idle")

    async def test_stop_while_connecting_does_not_resurrect_the_session(self):
        gate = asyncio.Event()

        async def slow_connect():
            await gate.wait()

        self.provider.connect = slow_connect
        task = asyncio.create_task(self.s.handle_text({"t": "start", "provider": "gemini", "sessionKey": SESSION}))
        await settle()
        self.assertEqual(self.s.chip_status()["voice"], "connecting")
        await self.s.handle_audio(LOUD)  # frames during connect must not raise
        await self.s.handle_text({"t": "stop"})
        gate.set()
        await task
        self.assertFalse(self.s.active)
        self.assertTrue(self.provider.closed)
        self.assertEqual(self.settings.minutes_today(), 0.0, "no usage counted for a cancelled connect")


class StatusRouteChipTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "d")
        self.ctx = main.Ctx(settings=self.settings, secret=SECRET, gateway_origin=GW, port=8123)
        self.client = TestClient(TestServer(main.make_app(self.ctx)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def get(self, key):
        t = f"/api/status?session_key={key}"
        return await (await self.client.get(t, headers=signed("GET", t, principal=False))).json()

    async def test_status_reports_the_live_state_only_for_the_focused_session(self):
        self.settings.set_key("gemini", KEY)
        s = vs.VoiceSession(page=FakePage(), settings=self.settings, gateway=FakeGateway([slot(SLOT, "W")]),
                            provider_factory=lambda name, **kw: ScriptedProvider(), tick_seconds=3600)
        await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": SESSION})
        self.ctx.current = self.ctx.last_session = s
        mine = await self.get(SESSION)
        self.assertEqual((mine["state"], mine["detail"]), ("ok", "listening"))
        other = await self.get("dashboard:chat-other")
        self.assertEqual((other["state"], other["voice"]), ("none", "idle"))
        await s.close()
        after = await self.get(SESSION)
        self.assertEqual(after["voice"], "idle")

    async def test_no_key_wins_over_idle(self):
        data = await self.get(SESSION)
        self.assertEqual((data["state"], data["detail"], data["voice"]), ("warn", "no key", "nokey"))

    async def test_response_has_only_the_fields_the_host_reads_plus_voice(self):
        self.settings.set_key("gemini", KEY)
        data = await self.get(SESSION)
        self.assertEqual(set(data), {"state", "tooltip", "detail", "voice"})
        self.assertNotIn(KEY, json.dumps(data))


if __name__ == "__main__":
    unittest.main()
