"""Voice going silent after a relay (owner session 2026-12-06 19:09-19:10 CET), and raw warnings in backend.log.

Real VoiceSession, real watcher, scripted provider. Covers: announcements wait for a quiet moment (owner not speaking,
model not mid-answer), overlapping relays and completions keep the next utterance working, a vendor that goes
silent while the owner talks is reconnected once per minute with a log line, and stderr/warnings are redacted from
the first line of the process."""

import array
import asyncio
import os
import subprocess
import sys
import unittest
import warnings
from pathlib import Path

from backend import voice_session as vs
from backend.providers import base as pb
from tests import test_relay as tr

ROOT = Path(__file__).resolve().parent.parent
LOUD = array.array("h", [12000, -12000] * 800).tobytes()  # 100 ms of 16 kHz PCM16 above HEARING_RMS


class Base(tr.SessionIntegrationTests.__base__):
    asyncSetUp = tr.SessionIntegrationTests.asyncSetUp
    asyncTearDown = tr.SessionIntegrationTests.asyncTearDown
    tick = tr.SessionIntegrationTests.tick
    start = tr.SessionIntegrationTests.start
    user_says = tr.SessionIntegrationTests.user_says
    wait_events = tr.SessionIntegrationTests.wait_events

    async def say(self, text, call_id, item):
        """One owner utterance with a provider item id, then the model's relay call; waits for the send."""
        n = len(self.gw.sent)
        self.provider.q.put_nowait(pb.Transcript("user", text, final=True, cumulative=True, item_id=item))
        self.provider.q.put_nowait(pb.TurnComplete())
        await asyncio.sleep(0.02)
        self.provider.q.put_nowait(pb.ToolCall(call_id, "relay_user_request", {}))
        for _ in range(100):
            await asyncio.sleep(0.01)
            if len(self.gw.sent) > n:
                return


class OverlappingRelayTests(Base):
    async def test_two_overlapping_relays_then_the_next_utterance_still_works(self):
        await self.start()
        # turn A: the session is still running when turn B is relayed 17 s later; both finish, then turn C.
        self.st.states = [{"running": True, "total": 5}, {"running": True, "total": 5}, {"running": True, "total": 7},
                          {"running": False, "total": 9, "last_assistant": "Listed 16 entries."}]
        await self.say("Okay, I will set a new product.", "c1", "i1")
        await self.say("List the files in the current folder.", "c2", "i2")
        await self.wait_events(1)
        await asyncio.sleep(0.05)
        anns = [e for e in self.provider.events_sent if e.startswith("[SESSION EVENT]")]
        self.assertEqual(len(anns), 1, "one announcement for the overlapping pair")
        self.assertFalse(self.s._watcher.active, "the watcher is not left running")
        # after relay + completion + announcement the next utterance is relayed as usual
        self.st.states = [{"running": False, "total": 11, "last_assistant": "Done."}]
        await self.say("Thanks, now stop.", "c3", "i3")
        self.assertEqual([t for _, t in self.gw.sent], ["Okay, I will set a new product.",
                                                        "List the files in the current folder.", "Thanks, now stop."])


class AnnouncementQuietTests(Base):
    async def asyncSetUp(self):
        await Base.asyncSetUp(self)
        self.real_sleeps = 0

        async def real_sleep(d):  # waits without moving the fake clock, so "quiet" depends on the events below
            self.real_sleeps += 1
            await asyncio.sleep(0.005)
        self.s._relay_sleep = real_sleep

    async def test_waits_while_the_model_is_answering_and_goes_in_after_turn_complete(self):
        await self.start()
        self.provider.q.put_nowait(pb.AudioOut(b"\x00\x00" * 240))  # the model starts speaking
        await asyncio.sleep(0.02)
        await self.s._announce(vs.Announcement("done", "t", "finished"))
        await asyncio.sleep(0.1)
        self.assertEqual(self.provider.events_sent, [], "not injected while the model speaks")
        self.provider.q.put_nowait(pb.TurnComplete())
        await self.s.handle_text({"t": "playback", "idle": True})
        for _ in range(50):
            await asyncio.sleep(0.01)
            if self.provider.events_sent:
                break
        self.assertEqual(len(self.provider.events_sent), 1)
        self.assertGreater(self.real_sleeps, 0)

    async def test_waits_while_the_owner_speaks(self):
        await self.start()
        await self.s.handle_audio(LOUD)  # heard now (fake clock does not move)
        await self.s._announce(vs.Announcement("done", "t", "finished"))
        await asyncio.sleep(0.08)
        self.assertEqual(self.provider.events_sent, [], "not injected while the owner talks")
        self.clock.t += vs.ANNOUNCE_QUIET + 0.1  # owner stopped
        for _ in range(50):
            await asyncio.sleep(0.01)
            if self.provider.events_sent:
                break
        self.assertEqual(len(self.provider.events_sent), 1)

    async def test_stop_drops_queued_announcements(self):
        await self.start()
        await self.s.handle_audio(LOUD)
        await self.s._announce(vs.Announcement("done", "t", "finished"))
        await self.s.stop("stopped")
        await asyncio.sleep(0.05)
        self.assertEqual(self.provider.events_sent, [])


class StallRecoveryTests(Base):
    async def test_owner_talks_vendor_silent_reconnects_once_per_minute(self):
        await self.start()
        with self.assertLogs("voice-mode", level="INFO") as cm:
            for _ in range(70):  # 7 s of speech, vendor answers nothing
                await self.s.handle_audio(LOUD)
            self.clock.t += vs.STALL_SECONDS + 1
            self.assertTrue(await self.s.check_stall())
            for _ in range(70):
                await self.s.handle_audio(LOUD)
            self.clock.t += vs.STALL_SECONDS + 1
            self.assertFalse(await self.s.check_stall(), "cooldown")
        self.assertEqual(self.provider.reconnected, 1)
        self.assertTrue(any("stall: no vendor event" in line for line in cm.output))
        self.assertIn("reconnecting", [e["state"] for e in self.page.of("state")])

    async def test_input_transcripts_count_as_vendor_activity(self):
        await self.start()
        for _ in range(70):
            await self.s.handle_audio(LOUD)
        self.provider.q.put_nowait(pb.Transcript("user", "still hearing you"))
        await asyncio.sleep(0.02)
        self.clock.t += vs.STALL_SECONDS + 1
        self.assertFalse(await self.s.check_stall())
        self.assertEqual(self.provider.reconnected, 0)

    async def test_stats_line_once_a_minute(self):
        await self.start()
        await self.s.handle_audio(LOUD)
        with self.assertLogs("voice-mode", level="INFO") as cm:
            self.clock.t += vs.STATS_SECONDS + 1
            await self.s.tick()
        line = next(x for x in cm.output if "voice stats:" in x)
        for part in ("uplink=1", "dropped=0", "vendor_events=", "announcements=", "speech_since_vendor="):
            self.assertIn(part, line)


class StderrRedactionTests(unittest.TestCase):
    def test_import_time_warnings_and_raw_prints_are_redacted(self):
        code = (
            "import sys, warnings\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from backend import redaction\n"
            "redaction.bootstrap()\n"
            "warnings.simplefilter('always')\n"
            "compile(\"x = '\\\\`'\\n\", '/Users/janedoe/.kiro/crew/apps/voice-mode/backend/gateway.py', 'exec')\n"
            "warnings.warn('state changed at /Users/janedoe/.kiro/crew/apps/voice-mode/backend/main.py', DeprecationWarning)\n"
            "print('raw /Users/janedoe/secret/path', file=sys.stderr)\n"
            "sys.stderr.flush()\n"
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SyntaxWarning", r.stderr)
        self.assertIn("~/.kiro/crew/apps/voice-mode/backend/gateway.py", r.stderr)
        self.assertIn("DeprecationWarning", r.stderr)
        self.assertNotIn("janedoe", r.stderr)

    def test_main_script_bootstraps_redaction_before_other_backend_imports(self):
        src = (ROOT / "backend" / "main.py").read_text()
        self.assertLess(src.index("_early_redaction.bootstrap()"), src.index("from backend import auth"))
        env = {k: v for k, v in os.environ.items() if k not in ("PORT", "KIROCREW_PROXY_SECRET")}
        r = subprocess.run([sys.executable, str(ROOT / "backend" / "main.py")], capture_output=True, text=True,
                           timeout=30, env=env, cwd=ROOT)
        self.assertEqual(r.returncode, 2)
        self.assertIn("refusing to start", r.stderr)

    def test_source_compiles_without_warnings(self):
        for p in (ROOT / "backend").rglob("*.py"):
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                compile(p.read_text(), str(p), "exec")

    def test_stop_reason_holder_does_not_mutate_a_started_app(self):
        from aiohttp import web
        from backend import main as m

        async def run():
            app = m.make_app(m.Ctx(settings=m.Settings(Path(__import__("tempfile").mkdtemp())), secret="s",
                                   gateway_origin="http://127.0.0.1:1", port=1))
            runner = web.AppRunner(app)
            await runner.setup()  # freezes the app, as run_app does before a signal can arrive
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", DeprecationWarning)
                    app[m.LIFECYCLE_KEY].stop_reason = "signal SIGTERM"
            finally:
                await runner.cleanup()
            return app[m.LIFECYCLE_KEY].stop_reason
        self.assertEqual(asyncio.run(run()), "signal SIGTERM")


if __name__ == "__main__":
    unittest.main()
