"""Usage counters and the read-time cost estimate."""

import asyncio
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from backend import main, pricing, usage
from backend import voice_session as vs
from backend.providers import base as pb
from backend.providers.gemini import GeminiProvider
from backend.providers.grok import GrokProvider
from backend.settings import Settings
from tests.fakes import FakeConnector, FakeGateway, FakePage, FakeSocket, slot
from tests.test_http import GW, SECRET, signed
from tests.test_voice_session import KEY, ScriptedProvider, settle

GEM = "gemini/gemini-4-live"
GROK = "grok/grok-voice-3.0"
TODAY = dt.date(2026, 12, 4)

META = {
    "promptTokenCount": 1025, "responseTokenCount": 800, "thoughtsTokenCount": 10, "totalTokenCount": 1825,
    "promptTokensDetails": [{"modality": "AUDIO", "tokenCount": 900}, {"modality": "TEXT", "tokenCount": 100}],
    "responseTokensDetails": [{"modality": "AUDIO", "tokenCount": 750}, {"modality": "TEXT", "tokenCount": 50}],
}


class CountersTests(unittest.TestCase):
    def test_gemini_counters_come_from_the_detail_arrays(self):
        c = usage.gemini_counters(META)
        self.assertEqual(c["input"], {"AUDIO": 900, "TEXT": 100})
        self.assertEqual(c["output"], {"AUDIO": 750, "TEXT": 50})
        self.assertEqual((c["thoughts"], c["unclassified_input"]), (10, 25))

    def test_odd_input_is_tolerated(self):
        c = usage.gemini_counters({"promptTokensDetails": [{"modality": "SMELL", "tokenCount": 5}, "x", {"tokenCount": True}],
                                   "cacheTokensDetails": [{"modality": "TEXT", "tokenCount": 7}]})
        self.assertEqual(c["input"], {"OTHER:SMELL": 5})
        self.assertEqual(c["cached"], {"TEXT": 7})

    def test_delta_for_cumulative_reports(self):
        a = usage.gemini_counters(META)
        b = usage.gemini_counters({**META, "promptTokensDetails": [{"modality": "AUDIO", "tokenCount": 1500}, {"modality": "TEXT", "tokenCount": 100}]})
        d = usage.delta(b, a)
        self.assertEqual(d["input"], {"AUDIO": 600, "TEXT": 0})
        self.assertEqual(d["output"], {"AUDIO": 0, "TEXT": 0})


class PricingTests(unittest.TestCase):
    def test_gemini_cost_from_the_dated_table(self):
        tokens = usage.gemini_counters(META)
        c = pricing.cost(GEM, {"tokens": tokens})
        expect = (900 * 3.00 + 100 * 0.75 + 750 * 12.00 + 50 * 4.50 + 10 * 4.50) / 1_000_000
        self.assertAlmostEqual(c["usd"], expect, places=9)
        self.assertEqual((c["unknown"], c["basis"]), ([], "tokens"))

    def test_grok_cost_is_minutes_times_008(self):
        c = pricing.cost(GROK, {"minutes": 12.5})
        self.assertEqual((c["usd"], c["basis"]), (1.0, "minutes"))

    def test_unknown_model_modality_and_cached_are_price_unknown_never_guessed(self):
        self.assertEqual(pricing.cost("gemini/gemini-9", {"minutes": 1})["usd"], None)
        self.assertEqual(pricing.cost("gemini/gemini-9", {"minutes": 1})["unknown"], ["model gemini/gemini-9"])
        c = pricing.cost(GEM, {"tokens": {"input": {"DOCUMENT": 100, "OTHER:SMELL": 3}, "cached": {"TEXT": 9}}})
        self.assertEqual(c["usd"], None)
        self.assertEqual(sorted(c["unknown"]), ["cached input", "input DOCUMENT", "input OTHER:SMELL"])
        c = pricing.cost(GEM, {"tokens": {"input": {"AUDIO": 1_000_000, "DOCUMENT": 5}}})
        self.assertEqual((c["usd"], c["unknown"]), (3.0, ["input DOCUMENT"]))

    def test_stale_after_60_days(self):
        self.assertFalse(pricing.stale(dt.date(2027, 2, 2)))
        self.assertTrue(pricing.stale(dt.date(2027, 2, 3)))

    def test_every_model_cites_a_source(self):
        for key, table in pricing.MODELS.items():
            self.assertTrue(table["source"].startswith("https://"), key)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = Settings(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_version1_minutes_file_migrates_and_still_counts_for_the_cap(self):
        today = self.st._today()
        (Path(self.tmp.name) / "usage.json").write_text(json.dumps({today: 14.183, "2026-12-01": 3.0}))
        self.assertAlmostEqual(self.st.minutes_today(), 14.183)
        self.st.add_usage(60, key=GEM)
        data = json.loads((Path(self.tmp.name) / "usage.json").read_text())
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["days"]["2026-12-01"], {"legacy": {"minutes": 3.0}}, "history is kept")
        self.assertEqual(data["days"][today][GEM]["minutes"], 1.0)
        self.assertAlmostEqual(self.st.minutes_today(), 15.183)

    def test_other_days_are_not_lost_any_more(self):
        self.st.update_usage(lambda d, day: usage.add_minutes(d, "2026-11-30", GROK, 2))
        self.st.add_usage(30, key=GROK)
        days = self.st.usage_data()["days"]
        self.assertIn("2026-11-30", days)
        self.assertIn(self.st._today(), days)

    def test_summary_periods_and_estimates(self):
        data = usage.migrate({})
        usage.add_minutes(data, "2026-12-04", GROK, 10)
        usage.add_minutes(data, "2026-12-01", GROK, 5)
        usage.add_minutes(data, "2026-11-20", GROK, 1)
        usage.add_tokens(data, "2026-12-04", GEM, usage.gemini_counters(META))
        usage.add_minutes(data, "2026-12-04", "legacy", 2)
        s = usage.summary(data, TODAY)
        g = s["models"][GROK]
        self.assertEqual((g["today"]["minutes"], g["month"]["minutes"], g["total"]["minutes"]), (10, 15, 16))
        self.assertAlmostEqual(g["month"]["cost"]["usd"], 1.2)
        self.assertEqual(s["models"][GEM]["today"]["tokens"]["input"], {"AUDIO": 900, "TEXT": 100})
        self.assertIsNone(s["models"]["legacy"]["total"]["cost"]["usd"])
        self.assertEqual((s["pricesChecked"], s["pricesStale"]), ("2026-12-04", False))
        self.assertIn("Not your vendor bill", s["tooltip"])
        self.assertNotIn("cost", json.dumps(data), "money is never stored, only computed at read time")


class SessionUsageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = Settings(Path(self.tmp.name))
        self.st.set_key("gemini", KEY)
        self.st.set_key("grok", "xai-" + "K" * 30)
        self.page = FakePage()

    async def asyncTearDown(self):
        self.tmp.cleanup()

    def gemini_session(self, sock):
        def factory(name, **kw):
            return GeminiProvider(api_key=kw["api_key"], connector=FakeConnector(sock), instructions_for=kw["instructions_for"],
                                  tools=kw["tools"], language=kw["language"])
        return vs.VoiceSession(page=self.page, settings=self.st, gateway=FakeGateway([slot("chat-1", "W")]),
                               provider_factory=factory, tick_seconds=3600)

    async def wait_for(self, cond):
        for _ in range(100):
            if cond():
                return
            await asyncio.sleep(0.01)

    async def test_gemini_last_report_of_each_turn_is_added_and_raw_is_logged_once(self):
        sock = FakeSocket([{"setupComplete": {}}])
        s = self.gemini_session(sock)
        with self.assertLogs("voice-mode", level="INFO") as cm:
            await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-1"})
            early = {**META, "responseTokensDetails": [{"modality": "AUDIO", "tokenCount": 1}]}
            sock.feed({"usageMetadata": early})
            sock.feed({"usageMetadata": META, "serverContent": {"turnComplete": True}})  # same message as turnComplete
            sock.feed({"serverContent": {"outputTranscription": {"text": "secret words"}}})
            sock.feed({"usageMetadata": META})
            sock.feed({"serverContent": {"turnComplete": True}})
            await self.wait_for(lambda: len(self.page.of("turn_complete")) >= 2)
        bucket = self.st.usage_data()["days"][self.st._today()][GEM]
        self.assertEqual(bucket["turns"], 2)
        self.assertEqual(bucket["tokens"]["output"], {"AUDIO": 1500, "TEXT": 100}, "early partial report is replaced")
        self.assertEqual(bucket["sessions"], 1)
        lines = [l for l in cm.output if "usage report" in l]
        self.assertEqual(len(lines), vs.USAGE_LOG_REPORTS)
        self.assertIn("promptTokensDetails", lines[0])
        self.assertNotIn("secret words", "\n".join(cm.output))
        self.assertNotIn(KEY, "\n".join(cm.output))
        await s.close()

    async def test_cumulative_mode_adds_deltas_per_socket(self):
        old = vs.GEMINI_USAGE_MODE
        vs.GEMINI_USAGE_MODE = "cumulative"
        try:
            sock = FakeSocket([{"setupComplete": {}}])
            s = self.gemini_session(sock)
            await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-1"})
            sock.feed({"usageMetadata": META, "serverContent": {"turnComplete": True}})
            bigger = {**META, "responseTokensDetails": [{"modality": "AUDIO", "tokenCount": 1000}, {"modality": "TEXT", "tokenCount": 50}]}
            sock.feed({"usageMetadata": bigger, "serverContent": {"turnComplete": True}})
            await self.wait_for(lambda: len(self.page.of("turn_complete")) >= 2)
            bucket = self.st.usage_data()["days"][self.st._today()][GEM]
            self.assertEqual(bucket["tokens"]["output"]["AUDIO"], 1000, "750 + delta 250")
            await s.close()
        finally:
            vs.GEMINI_USAGE_MODE = old

    async def test_report_still_pending_at_stop_is_kept(self):
        sock = FakeSocket([{"setupComplete": {}}])
        s = self.gemini_session(sock)
        await s.handle_text({"t": "start", "provider": "gemini", "sessionKey": "dashboard:chat-1"})
        sock.feed({"usageMetadata": META})
        await asyncio.sleep(0.05)
        await s.handle_text({"t": "stop"})
        self.assertEqual(self.st.usage_data()["days"][self.st._today()][GEM]["tokens"]["input"]["AUDIO"], 900)

    async def test_minutes_are_recorded_per_provider_and_grok_usage_is_kept_unpriced(self):
        sock = FakeSocket()
        clock = [1000.0]

        def factory(name, **kw):
            return GrokProvider(api_key=kw["api_key"], connector=FakeConnector(sock), instructions_for=kw["instructions_for"],
                                tools=kw["tools"], language=kw["language"])

        s = vs.VoiceSession(page=self.page, settings=self.st, gateway=FakeGateway([]), provider_factory=factory,
                            tick_seconds=3600, clock=lambda: clock[0])
        await s.handle_text({"t": "start", "provider": "grok", "sessionKey": "dashboard:chat-1"})
        sock.feed({"type": "response.done", "response": {"usage": {"input_audio_seconds": 4.5, "output": {"audio_seconds": 3}}}})
        sock.feed({"type": "response.done", "response": {"status": "completed"}})
        await self.wait_for(lambda: len(self.page.of("turn_complete")) >= 2)
        clock[0] += 90
        await s.handle_text({"t": "stop"})
        b = self.st.usage_data()["days"][self.st._today()][GROK]
        self.assertAlmostEqual(b["minutes"], 1.5)
        self.assertEqual(b["reported"], {"input_audio_seconds": 4.5, "output.audio_seconds": 3})
        self.assertAlmostEqual(pricing.cost(GROK, b)["usd"], 0.12)

    async def test_test_tone_mode_records_nothing(self):
        s = vs.VoiceSession(page=self.page, settings=self.st, gateway=FakeGateway([]),
                            provider_factory=lambda name, **kw: ScriptedProvider(), tick_seconds=3600)
        await s.handle_text({"t": "start", "provider": "test"})
        await s.handle_text({"t": "stop"})
        self.assertEqual(self.st.usage_data()["days"], {})


class UsageRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = Settings(Path(self.tmp.name) / "d")
        self.ctx = main.Ctx(settings=self.st, secret=SECRET, gateway_origin=GW, port=8123)
        self.client = TestClient(TestServer(main.make_app(self.ctx)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def test_owner_only_and_shape(self):
        self.st.add_usage(120, key=GROK)
        self.assertEqual((await self.client.get("/api/usage")).status, 401)
        r = await self.client.get("/api/usage", headers=signed("GET", "/api/usage", kind="app-token"))
        self.assertEqual(r.status, 403)
        r = await self.client.get("/api/usage", headers=signed("GET", "/api/usage"))
        data = await r.json()
        self.assertAlmostEqual(data["models"][GROK]["today"]["cost"]["usd"], 0.16)
        self.assertEqual(data["geminiTier"], "free")
        self.assertIn("sources", data)
        self.assertNotIn(KEY, json.dumps(data))


class UiStaticTests(unittest.TestCase):
    def test_settings_shows_estimates_with_tooltip_and_price_unknown(self):
        src = (Path(__file__).resolve().parent.parent / "ui" / "dist" / "settings.mjs").read_text()
        for needle in ("Usage per model (estimate)", "price unknown", "estimate`", "title: u.tooltip", "u.pricesStale",
                       "${apiBase}/usage", "tokens n/a, billed per minute"):
            self.assertIn(needle, src, needle)


if __name__ == "__main__":
    unittest.main()
