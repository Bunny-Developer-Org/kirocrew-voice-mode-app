"""'Improve my prompts': the real prompt_cleanup module and a real VoiceSession relay flow, with a fake vendor HTTP client
(no network). The rewrite sees only the owner's transcript; any failure sends the words as spoken; no text is logged."""

import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend import pricing
from backend import prompt_cleanup as pc
from backend.providers import base as pb
from backend.settings import Settings, SettingsError
from tests import test_relay as tr

ROOT = Path(__file__).resolve().parent.parent
SPOKEN = "No problem. Can you tell me, do you see what the repo is for? What is the purpose?"
CLEAN = "What is this repository for? Describe its purpose."


class FakeHttp:
    def __init__(self, status=200, data=None, delay=0.0, raises=None):
        self.status, self.data, self.delay, self.raises = status, data, delay, raises
        self.calls = []

    async def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.raises:
            raise self.raises
        return self.status, self.data


def gemini_ok(text=CLEAN):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 12,
                              "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 120}],
                              "responseTokensDetails": [{"modality": "TEXT", "tokenCount": 12}]}}


def grok_ok(text=CLEAN):
    return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 110, "completion_tokens": 10}}


class CleanupModuleTests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_request_holds_only_the_transcript_and_language(self):
        http = FakeHttp(data=gemini_ok())
        r = await pc.improve("gemini", "k" * 20, SPOKEN, "en-US", http=http)
        self.assertTrue(r.rewritten)
        self.assertEqual(r.text, CLEAN)
        call = http.calls[0]
        self.assertIn(pc.GEMINI_MODEL, call["url"])
        self.assertEqual(call["headers"]["x-goog-api-key"], "k" * 20)
        self.assertEqual(len(call["body"]["contents"]), 1, "no history")
        self.assertEqual(call["body"]["contents"][0]["parts"][0]["text"], f"Language hint: en-US\nSpoken words:\n{SPOKEN}")
        self.assertEqual(call["body"]["systemInstruction"]["parts"][0]["text"], pc.SYSTEM)
        self.assertEqual(r.usage_key, "gemini/gemini-3.5-flash-lite")
        self.assertEqual(r.counters["input"], {"TEXT": 120})

    async def test_grok_request_shape_and_usage(self):
        http = FakeHttp(data=grok_ok())
        r = await pc.improve("grok", "x" * 20, SPOKEN, "en-US", http=http)
        self.assertTrue(r.rewritten)
        body = http.calls[0]["body"]
        self.assertEqual(body["model"], pc.GROK_MODEL)
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        self.assertEqual(http.calls[0]["url"], pc.GROK_URL)
        self.assertEqual(r.counters, {"input": {"TEXT": 110}, "output": {"TEXT": 10}})

    async def test_fallbacks_send_the_words_as_spoken(self):
        cases = [
            (FakeHttp(data=gemini_ok(), delay=0.3), {"timeout": 0.05}, "timeout"),
            (FakeHttp(status=429, data={"error": {}}), {}, "http_429"),
            (FakeHttp(data={"candidates": []}), {}, "bad_response"),
            (FakeHttp(data=gemini_ok("   ")), {}, "empty"),
            (FakeHttp(data=gemini_ok("x" * (4 * len(SPOKEN) + 1))), {}, "too_long"),
            (FakeHttp(raises=OSError("boom")), {}, "error:OSError"),
        ]
        for http, kw, reason in cases:
            r = await pc.improve("gemini", "k" * 20, SPOKEN, "en-US", http=http, **kw)
            self.assertFalse(r.rewritten, reason)
            self.assertEqual(r.text, SPOKEN, reason)
            self.assertEqual(r.reason, reason)
        r = await pc.improve("gemini", None, SPOKEN, "en-US", http=FakeHttp(data=gemini_ok()))
        self.assertEqual((r.text, r.reason), (SPOKEN, "no_key"))

    def test_output_cleaning(self):
        self.assertEqual(pc.clean_output('```\n"List the files."\n```'), "List the files.")
        self.assertEqual(pc.clean_output("Prompt: List the files."), "List the files.")
        self.assertEqual(pc.clean_output("\u201cList the files.\u201d"), "List the files.")

    def test_prices_are_in_the_dated_table(self):
        c = pricing.cost("gemini/gemini-3.5-flash-lite", {"tokens": {"input": {"TEXT": 1_000_000}, "output": {"TEXT": 1_000_000}}})
        self.assertEqual(c["usd"], 2.8)
        c = pricing.cost("grok/grok-4.20-0309-non-reasoning", {"tokens": {"input": {"TEXT": 1_000_000}, "output": {"TEXT": 0}}})
        self.assertEqual(c["usd"], 1.25)


class SettingTests(unittest.TestCase):
    def test_default_on_and_boolean(self):
        s = Settings(Path(tempfile.mkdtemp()))
        self.assertIs(s.get_config()["improvePrompts"], True)
        self.assertIs(s.update_config({"improvePrompts": False})["improvePrompts"], False)
        with self.assertRaises(SettingsError):
            s.update_config({"improvePrompts": "yes"})


class RelayFlowTests(tr.SessionIntegrationTests.__base__):
    asyncSetUp = tr.SessionIntegrationTests.asyncSetUp
    asyncTearDown = tr.SessionIntegrationTests.asyncTearDown
    tick = tr.SessionIntegrationTests.tick
    start = tr.SessionIntegrationTests.start

    async def relay(self, http):
        self.s._cleanup_http = http
        self.st.states = [{"running": False, "total": 7, "last_assistant": "ok"}]
        with self.assertLogs("voice-mode", level="INFO") as cm:
            await self.start()
            self.provider.q.put_nowait(pb.Transcript("user", SPOKEN, final=True, cumulative=True, item_id="i1"))
            self.provider.q.put_nowait(pb.ToolCall("c1", "relay_user_request", {}))
            for _ in range(100):
                await asyncio.sleep(0.01)
                if self.gw.sent:
                    break
            await asyncio.sleep(0.05)
        return "\n".join(cm.output)

    async def test_rewrite_is_sent_and_the_page_shows_sent_as(self):
        log = await self.relay(FakeHttp(data=gemini_ok()))
        self.assertEqual(self.gw.sent, [(tr.FOCUS, CLEAN)])
        ev = self.page.of("relayed")[0]
        self.assertEqual((ev["text"], ev["rewritten"], ev["asSpoken"]), (CLEAN, True, False))
        self.assertIn("prompt cleanup: provider=gemini rewritten=yes latency_ms=", log)
        for leak in ("repo is for", "purpose", "Describe its"):
            self.assertNotIn(leak, log, leak)
        usage = json.loads((Path(self.tmp.name) / "usage.json").read_text())
        self.assertIn("gemini/gemini-3.5-flash-lite", json.dumps(usage))

    async def test_timeout_sends_as_spoken(self):
        pc_timeout = pc.TIMEOUT_SECONDS
        pc.TIMEOUT_SECONDS = 0.05
        try:
            log = await self.relay(FakeHttp(data=gemini_ok(), delay=0.3))
        finally:
            pc.TIMEOUT_SECONDS = pc_timeout
        self.assertEqual(self.gw.sent, [(tr.FOCUS, SPOKEN)])
        ev = self.page.of("relayed")[0]
        self.assertEqual((ev["rewritten"], ev["asSpoken"]), (False, True))
        self.assertIn("rewritten=no", log)
        self.assertNotIn("repo is for", log)

    async def test_setting_off_makes_no_call(self):
        self.settings.update_config({"improvePrompts": False})
        http = FakeHttp(data=gemini_ok())
        await self.relay(http)
        self.assertEqual(http.calls, [])
        self.assertEqual(self.gw.sent, [(tr.FOCUS, SPOKEN)])
        ev = self.page.of("relayed")[0]
        self.assertEqual((ev["rewritten"], ev["asSpoken"]), (False, False))

    async def test_confirm_card_shows_the_rewrite_and_the_original(self):
        self.settings.update_config({"confirmBeforeSending": True})
        await self.relay(FakeHttp(data=gemini_ok()))
        card = self.page.of("pending")[0]
        self.assertEqual((card["text"], card["original"]), (CLEAN, SPOKEN))
        self.assertEqual(self.gw.sent, [], "nothing goes out before the click")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PanelNodeTests(unittest.TestCase):
    def test_real_store_and_labels(self):
        r = subprocess.run(["node", "--no-deprecation", "--import", str(ROOT / "tests" / "node_stubs" / "register.mjs"),
                            str(ROOT / "tests" / "improve_check.mjs")], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("improve checks ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
