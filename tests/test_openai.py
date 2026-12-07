"""OpenAI Realtime adapter, usage, prompt cleanup and the session around it.

Everything runs against a local fake socket that replays event sequences in the shape the OpenAI docs show
(https://developers.openai.com/api/reference/resources/realtime/server-events.md). No network, no key. The shapes are
read from the docs, not recorded from a live session; the first live run is the real check."""

import array
import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path

from backend import pricing, usage
from backend import prompt_cleanup as pc
from backend import voice_session as vs
from backend.broker import TOOL_DECLARATIONS
from backend.providers import base as pb
from backend.providers.openai import OpenAIProvider, Resampler16to24
from backend.settings import Settings, SettingsError
from tests import test_relay as tr
from tests.fakes import FakeConnector, FakePage, FakeSocket
from tests.test_providers import take

KEY = "sk-proj-" + "A1b2C3d4" * 6
AKEY = "sk-ant-api03-" + "Z9y8X7w6" * 6


def pcm(samples):
    return array.array("h", samples).tobytes()


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


class ev:
    """Server events as the docs show them."""

    n = 0

    @classmethod
    def mk(cls, type_, **kw):
        cls.n += 1
        return {"type": type_, "event_id": f"event_{cls.n}", **kw}

    @classmethod
    def user_delta(cls, item, delta):
        return cls.mk("conversation.item.input_audio_transcription.delta", item_id=item, content_index=0, delta=delta)

    @classmethod
    def user_done(cls, item, text):
        return cls.mk("conversation.item.input_audio_transcription.completed", item_id=item, content_index=0, transcript=text)

    @classmethod
    def created(cls, rid="resp_1"):
        return cls.mk("response.created", response={"id": rid, "status": "in_progress", "output": []})

    @classmethod
    def done(cls, rid="resp_1", status="completed", usage_=None, **kw):
        r = {"id": rid, "status": status, "output": [], **kw}
        if usage_ is not None:
            r["usage"] = usage_
        return cls.mk("response.done", response=r)

    @classmethod
    def call(cls, call_id, name="relay_user_request", args='{"turn_id": 1}'):
        return cls.mk("response.function_call_arguments.done", response_id="resp_1", item_id="fc_1", output_index=0,
                      call_id=call_id, name=name, arguments=args)


def make(*, sock=None, **kw):
    sock = sock or FakeSocket()
    conn = FakeConnector(sock)
    p = OpenAIProvider(api_key=KEY, connector=conn, instructions_for=lambda lang: f"instructions[{lang}]",
                       tools=TOOL_DECLARATIONS, **kw)
    return p, sock, conn


def types(sock):
    return [m["type"] for m in sock.sent_json()]


class ResamplerTests(unittest.TestCase):
    def test_ratio_and_values(self):
        out = array.array("h")
        out.frombytes(Resampler16to24().process(pcm([0, 300, 600, 900, 1200, 1500])))
        # output n sits at input position 2n/3; a sample needs its right neighbour, so the last position waits for the next chunk
        self.assertEqual(list(out), [0, 200, 400, 600, 800, 1000, 1200, 1400])

    def test_chunking_does_not_change_the_output(self):
        src = [int(12000 * ((i % 40) - 20) / 20) for i in range(1600)]
        whole = Resampler16to24().process(pcm(src))
        r = Resampler16to24()
        parts = b"".join(r.process(pcm(src[i:i + 97])) for i in range(0, len(src), 97))
        self.assertEqual(parts, whole)
        self.assertAlmostEqual(len(whole) / 2, len(src) * 1.5, delta=2)

    def test_odd_byte_and_empty_input(self):
        r = Resampler16to24()
        self.assertEqual(r.process(b""), b"")
        self.assertEqual(r.process(b"\x01"), b"")


class SessionSetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_headers_and_session_update(self):
        p, sock, conn = make(language="en-US", transcription_languages=["pl-PL"], voice="cedar")
        await p.connect()
        url, headers = conn.calls[0]
        self.assertEqual(url, "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1")
        self.assertNotIn(KEY, url)
        self.assertEqual(headers, {"Authorization": f"Bearer {KEY}"})
        msg = sock.sent_json()[0]
        self.assertEqual(msg["type"], "session.update")
        s = msg["session"]
        self.assertEqual(s["type"], "realtime")
        self.assertEqual(s["output_modalities"], ["audio"])
        self.assertEqual(s["instructions"], "instructions[en-US]")
        self.assertEqual(s["audio"]["input"]["format"], {"type": "audio/pcm", "rate": 24000})
        self.assertEqual(s["audio"]["output"], {"format": {"type": "audio/pcm", "rate": 24000}, "voice": "cedar"})
        self.assertEqual(s["audio"]["input"]["transcription"], {"model": "gpt-live-transcribe", "languages": ["en", "pl"]})
        self.assertNotIn("language", s["audio"]["input"]["transcription"], "never both language and languages")
        self.assertEqual(s["audio"]["input"]["turn_detection"]["type"], "server_vad")
        self.assertEqual(s["reasoning"], {"effort": "minimal"})
        names = {t["name"] for t in s["tools"]}
        self.assertEqual(names, {t["name"] for t in TOOL_DECLARATIONS})
        self.assertTrue(all(t["type"] == "function" for t in s["tools"]))

    async def test_default_voice_and_no_hint_when_no_language_maps(self):
        p, sock, _ = make(language="und")
        await p.connect()
        s = sock.sent_json()[0]["session"]
        self.assertEqual(s["audio"]["output"]["voice"], "marin")
        self.assertEqual(s["audio"]["input"]["transcription"], {"model": "gpt-live-transcribe"})

    async def test_uplink_is_resampled_to_24k_and_base64(self):
        p, sock, _ = make()
        await p.send_audio(pcm([1] * 160))  # not connected yet: dropped
        await p.connect()
        await p.send_audio(pcm([0, 300, 600, 900, 1200, 1500]))
        m = sock.sent_json()[-1]
        self.assertEqual(m["type"], "input_audio_buffer.append")
        self.assertEqual(list(array.array("h", base64.b64decode(m["audio"]))), [0, 200, 400, 600, 800, 1000, 1200, 1400])

    async def test_update_language_sends_partial_session_update(self):
        p, sock, _ = make(language="en-US", transcription_languages=["pl-PL"])
        await p.connect()
        self.assertEqual(await p.update_language("de-DE"), "hint+instructions")
        s = sock.sent_json()[-1]["session"]
        self.assertEqual(s["instructions"], "instructions[de-DE]")
        self.assertEqual(s["audio"]["input"]["transcription"]["languages"], ["de", "pl"])


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def run_events(self, msgs, n):
        p, sock, _ = make()
        await p.connect()
        for m in msgs:
            sock.feed(m)
        return p, sock, await take(p.events(), n)

    async def test_audio_and_assistant_transcript(self):
        raw = pcm([1, 2, 3])
        _, _, out = await self.run_events([
            ev.mk("response.output_audio.delta", response_id="r1", item_id="i1", delta=b64(raw)),
            ev.mk("response.output_audio_transcript.delta", response_id="r1", item_id="i1", delta="Hello"),
        ], 2)
        self.assertEqual(out[0], pb.AudioOut(raw))
        self.assertEqual(out[1], pb.Transcript("assistant", "Hello", item_id="i1"))

    async def test_user_transcript_deltas_accumulate_per_item_and_completed_replaces(self):
        _, _, out = await self.run_events([
            ev.user_delta("u1", "Where can"), ev.user_delta("u1", " I find"), ev.user_done("u1", "Where can I find the log?"),
            ev.user_delta("u2", "Next"),
        ], 4)
        self.assertEqual([(t.text, t.final, t.cumulative, t.item_id) for t in out], [
            ("Where can", False, True, "u1"), ("Where can I find", False, True, "u1"),
            ("Where can I find the log?", True, True, "u1"), ("Next", False, True, "u2")])

    async def test_duplicate_event_id_is_ignored(self):
        d = ev.user_delta("u1", "Hello")
        _, _, out = await self.run_events([d, dict(d), ev.user_delta("u1", " there")], 2)
        self.assertEqual([t.text for t in out], ["Hello", "Hello there"])

    async def test_late_delta_after_completed_and_repeated_completed(self):
        done = ev.user_done("u1", "Final words here")
        _, _, out = await self.run_events([done, ev.user_delta("u1", " late"), ev.user_done("u1", "Final words here"),
                                           ev.user_delta("u2", "Other")], 3)
        self.assertEqual([(t.text, t.final) for t in out], [("Final words here", True), ("Final words here", True), ("Other", False)])

    async def test_transcription_failed_is_reported_without_text_except_for_unintelligible(self):
        _, _, out = await self.run_events([
            ev.mk("conversation.item.input_audio_transcription.failed", item_id="u1", content_index=0,
                  error={"type": "transcription_error", "code": "audio_unintelligible", "message": "x"}),
            ev.mk("conversation.item.input_audio_transcription.failed", item_id="u2", content_index=0,
                  error={"type": "server_error", "code": "model_unavailable", "message": "private words"}),
        ], 1)
        self.assertEqual(out, [pb.ProviderError("input transcription failed: server_error model_unavailable")])

    async def test_speech_started_interrupts_and_drops_the_cancelled_answer_audio(self):
        _, _, out = await self.run_events([
            ev.created("r1"),
            ev.mk("response.output_audio.delta", response_id="r1", item_id="i1", delta=b64(pcm([5, 5]))),
            ev.mk("input_audio_buffer.speech_started", audio_start_ms=1000, item_id="u1"),
            ev.mk("response.output_audio.delta", response_id="r1", item_id="i1", delta=b64(pcm([6, 6]))),  # in flight
            ev.done("r1", status="cancelled"),
            ev.created("r2"),
            ev.mk("response.output_audio.delta", response_id="r2", item_id="i2", delta=b64(pcm([7, 7]))),
        ], 4)
        self.assertEqual([type(e).__name__ for e in out], ["AudioOut", "Interrupted", "TurnComplete", "AudioOut"])
        self.assertEqual(out[3].pcm, pcm([7, 7]))

    async def test_response_done_reports_usage_then_turn_complete(self):
        u = {"total_tokens": 253, "input_tokens": 132, "output_tokens": 121}
        _, _, out = await self.run_events([ev.done(usage_=u)], 2)
        self.assertEqual(out, [pb.Usage(u), pb.TurnComplete()])

    async def test_failed_response_names_the_error_code(self):
        _, _, out = await self.run_events([ev.done(status="failed", status_details={
            "type": "failed", "error": {"type": "server_error", "code": "internal", "message": "private"}})], 2)
        self.assertEqual(out[0], pb.ProviderError("response failed: server_error internal"))
        self.assertIsInstance(out[1], pb.TurnComplete)

    async def test_error_event_carries_class_and_code_token(self):
        _, _, out = await self.run_events([ev.mk("error", error={
            "type": "invalid_request_error", "code": "invalid_api_key", "message": "Incorrect API key provided.", "param": None})], 1)
        self.assertEqual(out, [pb.ProviderError("openai error invalid_request_error invalid_api_key: Incorrect API key provided.")])

    async def test_close_yields_closed_and_an_exception_names_its_class(self):
        p, sock, _ = make()
        await p.connect()
        await sock.close()
        self.assertEqual([type(e).__name__ for e in await take(p.events(), 1)], ["Closed"])

        p2, sock2, _ = make()
        await p2.connect()
        sock2.feed(ev.created())

        it = p2._it
        orig = it.__anext__
        calls = []

        async def anext():
            if calls:
                raise ConnectionResetError("reset")
            calls.append(1)
            return await orig()
        it.__anext__ = anext
        out = await take(p2.events(), 1)
        self.assertEqual(out, [pb.ProviderError("connection error: ConnectionResetError")])


class ToolFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_call_parsed_partial_and_duplicate_calls_ignored(self):
        p, sock, _ = make()
        await p.connect()
        sock.feed(ev.call("c1", args='{"turn_id": 3}'))
        sock.feed(ev.call("c2", args='{"turn_id": '))  # cut off by an interruption
        sock.feed(ev.call("c1", args='{"turn_id": 3}'))  # same call again, new event id
        sock.feed(ev.call("c3", args="[1]"))
        sock.feed(ev.call("c4", args=""))
        out = await take(p.events(), 2)
        self.assertEqual(out, [pb.ToolCall("c1", "relay_user_request", {"turn_id": 3}), pb.ToolCall("c4", "relay_user_request", {})])

    async def test_response_create_waits_for_playback_and_for_the_open_response(self):
        p, sock, _ = make()
        await p.connect()
        sock.feed(ev.created("r1"))
        sock.feed(ev.call("c1"))
        gen = p.events()
        await take(gen, 1)  # ToolCall
        await p.send_tool_result("c1", "relay_user_request", {"status": "accepted"})
        out_item = sock.sent_json()[-1]
        self.assertEqual(out_item["item"]["type"], "function_call_output")
        self.assertEqual(json.loads(out_item["item"]["output"]), {"status": "accepted"})
        await p.playback_idle()
        self.assertNotIn("response.create", types(sock), "a response is still open")
        sock.feed(ev.done("r1"))
        await take(gen, 1)  # TurnComplete: the deferred create goes out now
        self.assertEqual(types(sock).count("response.create"), 1)
        await p.playback_idle()
        self.assertEqual(types(sock).count("response.create"), 1, "no second create")

    async def test_parallel_batch_waits_for_all_outputs(self):
        p, sock, _ = make()
        await p.connect()
        sock.feed(ev.call("a"))
        sock.feed(ev.call("b"))
        await take(p.events(), 2)
        await p.send_tool_result("a", "x", {})
        await p.playback_idle()
        self.assertNotIn("response.create", types(sock))
        await p.send_tool_result("b", "x", {})
        await p.playback_idle()
        self.assertEqual(types(sock).count("response.create"), 1)

    async def test_owner_speech_cancels_the_pending_create(self):
        p, sock, _ = make()
        await p.connect()
        await p.send_event("[SESSION EVENT] done")
        sock.feed(ev.mk("input_audio_buffer.speech_started", audio_start_ms=0, item_id="u1"))
        sock.feed(ev.mk("input_audio_buffer.speech_stopped", audio_end_ms=900, item_id="u1"))
        await take(p.events(), 1)
        await asyncio.sleep(0.01)
        await p.playback_idle()
        self.assertNotIn("response.create", types(sock), "the server answers the new utterance by itself")

    async def test_already_has_active_response_error_is_retried_not_shown(self):
        p, sock, _ = make()
        await p.connect()
        await p.send_event("[SESSION EVENT] done")
        await p.playback_idle()
        self.assertEqual(types(sock).count("response.create"), 1)
        sock.feed(ev.mk("error", error={"type": "invalid_request_error", "code": "conversation_already_has_active_response",
                                        "message": "x"}))
        sock.feed(ev.done("r9"))
        out = await take(p.events(), 1)
        self.assertIsInstance(out[0], pb.TurnComplete, "no ProviderError for the overlap")
        self.assertEqual(types(sock).count("response.create"), 2)


class LanguageHintRefusedTests(unittest.IsolatedAsyncioTestCase):
    async def test_refused_languages_are_retried_once_without_the_hint(self):
        p, sock, _ = make(language="pl-PL")
        await p.connect()
        self.assertEqual(sock.sent_json()[0]["session"]["audio"]["input"]["transcription"]["languages"], ["pl"])
        err = {"type": "invalid_request_error", "code": "invalid_value", "param": "session.audio.input.transcription.languages",
               "message": "Unsupported language"}
        sock.feed(ev.mk("error", error=err))
        sock.feed(ev.mk("error", error={**err, "code": "again"}))
        sock.feed(ev.created())
        with self.assertLogs("voice-mode", level="INFO") as cm:
            out = await take(p.events(), 1)
        retry = sock.sent_json()[-1]
        self.assertEqual(retry["session"]["audio"]["input"]["transcription"], {"model": "gpt-live-transcribe"})
        self.assertEqual(types(sock).count("session.update"), 2)
        self.assertIsInstance(out[0], pb.ProviderError, "the second refusal is shown")
        self.assertIn("code=invalid_value", "\n".join(cm.output))


class UsageAndPricingTests(unittest.TestCase):
    RAW = {"total_tokens": 253, "input_tokens": 132, "output_tokens": 121, "input_token_details": {
        "text_tokens": 119, "audio_tokens": 13, "image_tokens": 0, "cached_tokens": 64,
        "cached_tokens_details": {"text_tokens": 64, "audio_tokens": 0, "image_tokens": 0}},
        "output_token_details": {"text_tokens": 30, "audio_tokens": 91}}

    def test_counters_move_cached_out_of_input(self):
        c = usage.openai_counters(self.RAW)
        self.assertEqual(c["input"], {"TEXT": 55, "AUDIO": 13})
        self.assertEqual(c["cached"], {"TEXT": 64})
        self.assertEqual(c["output"], {"TEXT": 30, "AUDIO": 91})
        self.assertNotIn("unclassified_input", c)
        self.assertNotIn("thoughts", c)

    def test_unitemised_output_is_kept_as_thoughts(self):
        c = usage.openai_counters({"input_tokens": 10, "output_tokens": 50, "output_token_details": {"text_tokens": 5, "audio_tokens": 20}})
        self.assertEqual(c["thoughts"], 25)
        self.assertEqual(c["unclassified_input"], 10)

    def test_garbage_is_ignored(self):
        self.assertEqual(usage.openai_counters({"input_token_details": "x", "output_token_details": [1]}),
                         {"input": {}, "output": {}, "cached": {}})

    def test_cost_prices_cached_tokens_and_leaves_gemini_unchanged(self):
        counters = {"tokens": {"input": {"AUDIO": 1_000_000}, "output": {"AUDIO": 1_000_000}, "cached": {"TEXT": 1_000_000}}}
        c = pricing.cost("openai/gpt-realtime-2.1", counters)
        self.assertAlmostEqual(c["usd"], 32 + 64 + 0.4)
        self.assertEqual(c["unknown"], [])
        g = pricing.cost("gemini/gemini-4-live", {"tokens": {"cached": {"TEXT": 5}}})
        self.assertEqual(g["unknown"], ["cached input"])

    def test_cleanup_model_is_priced(self):
        c = pricing.cost("anthropic/claude-haiku-5-5", {"tokens": {"input": {"TEXT": 1_000_000}, "output": {"TEXT": 1_000_000}}})
        self.assertAlmostEqual(c["usd"], 0.60)
        self.assertIn("anthropic", pricing.SOURCES)


class CleanupRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_openai_cleanup_calls_anthropic_haiku(self):
        seen = {}

        async def http(method, url, headers, body, timeout):
            seen.update(method=method, url=url, headers=headers, body=body, timeout=timeout)
            return 200, {"content": [{"type": "thinking", "thinking": "x"}, {"type": "text", "text": "Show me the log."}],
                         "usage": {"input_tokens": 40, "output_tokens": 6}}

        r = await pc.improve("openai", AKEY, "uh show me the the log", "en-US", http=http)
        self.assertEqual((seen["method"], seen["url"]), ("POST", "https://api.anthropic.com/v1/messages"))
        self.assertEqual(seen["headers"]["x-api-key"], AKEY)
        self.assertIn("anthropic-version", seen["headers"])
        self.assertNotIn("Authorization", seen["headers"])
        self.assertEqual(seen["body"]["model"], "claude-haiku-5-5")
        self.assertEqual(seen["body"]["max_tokens"], pc.MAX_OUTPUT_TOKENS)
        self.assertEqual(seen["body"]["messages"][0]["role"], "user")
        self.assertIn("uh show me the the log", seen["body"]["messages"][0]["content"])
        self.assertEqual(seen["timeout"], 2.5)
        self.assertTrue(r.rewritten)
        self.assertEqual((r.text, r.usage_key), ("Show me the log.", "anthropic/claude-haiku-5-5"))
        self.assertEqual(r.counters, {"input": {"TEXT": 40}, "output": {"TEXT": 6}})
        self.assertEqual(pricing.cost(r.usage_key, {"tokens": r.counters})["unknown"], [])

    async def test_gemini_and_grok_models_unchanged(self):
        self.assertEqual((pc.MODELS["gemini"], pc.MODELS["grok"]), ("gemini-3.5-flash-lite", "grok-4.20-0309-non-reasoning"))

    async def test_http_error_falls_back_with_the_status_in_the_reason(self):
        async def http(*a):
            return 401, {"type": "error", "error": {"type": "authentication_error", "message": "bad key"}}
        r = await pc.improve("openai", AKEY, "show me the log please", "en-US", http=http)
        self.assertEqual((r.rewritten, r.reason, r.text), (False, "http_401", "show me the log please"))

    async def test_timeout_falls_back_to_the_spoken_words(self):
        async def http(*a):
            await asyncio.sleep(5)
        r = await pc.improve("openai", AKEY, "show me the log please", "en-US", http=http, timeout=0.05)
        self.assertEqual((r.rewritten, r.reason, r.text), (False, "timeout", "show me the log please"))

    async def test_exception_reason_is_the_class_only(self):
        async def http(*a):
            raise ConnectionResetError("secret text in message")
        r = await pc.improve("openai", AKEY, "show me the log please", "en-US", http=http)
        self.assertEqual(r.reason, "error:ConnectionResetError")

    async def test_missing_anthropic_key_makes_no_call(self):
        async def http(*a):
            raise AssertionError("no call without a key")
        r = await pc.improve("openai", None, "show me the log please", "en-US", http=http)
        self.assertEqual((r.rewritten, r.reason, r.text, r.usage_key), (False, "no_anthropic_key", "show me the log please", ""))

    async def test_response_without_text_block_falls_back(self):
        async def http(*a):
            return 200, {"content": [{"type": "thinking", "thinking": "x"}], "usage": {"input_tokens": 9, "output_tokens": 512}}
        r = await pc.improve("openai", AKEY, "show me the log please", "en-US", http=http)
        self.assertEqual((r.rewritten, r.reason), (False, "bad_response"))
        self.assertEqual(r.usage_key, "anthropic/claude-haiku-5-5")  # tokens were spent: still counted


class AnthropicKeyStoreTests(unittest.TestCase):
    def test_anthropic_key_is_stored_masked_and_not_a_voice_provider(self):
        from backend.settings import PROVIDERS
        with tempfile.TemporaryDirectory() as d:
            st = Settings(Path(d))
            st.set_key("anthropic", AKEY)
            view = st.public_view()
            self.assertEqual(view["anthropic"], {"set": True, "last4": AKEY[-4:]})
            self.assertNotIn(AKEY, json.dumps(view))
            self.assertEqual(st.get_key("anthropic"), AKEY)
            self.assertNotIn("anthropic", PROVIDERS)
            with self.assertRaises(SettingsError):
                st.update_config({"provider": "anthropic"})
            st.delete_key("anthropic")
            self.assertFalse(st.public_view()["anthropic"]["set"])

    def test_log_redaction_covers_the_anthropic_key(self):
        from backend.redaction import Redactor
        r = Redactor(lambda: [AKEY])
        self.assertNotIn(AKEY, r(f"call failed key {AKEY} x-api-key: {AKEY}"))


# -- the session around the provider ---------------------------------------------------------------------------

class OpenAISession(unittest.IsolatedAsyncioTestCase):
    """Real VoiceSession, broker, relay and watcher; real OpenAIProvider over a fake socket."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name))
        self.settings.set_key("openai", KEY)
        self.settings.update_config({"greeting": False, "improvePrompts": False})
        self.page = FakePage()
        self.gw = tr.FakeGateway(list(tr.SLOTS), {tr.FOCUS: dict(tr.DETAILS[tr.FOCUS])})
        self.sock = FakeSocket()
        self.clock = tr.Clock()
        self.st = tr.SessionState(self.gw, self.clock, [])
        self.provider = None

        def factory(name, **kw):
            self.provider = OpenAIProvider(api_key=kw["api_key"], connector=FakeConnector(self.sock),
                                           instructions_for=kw["instructions_for"], tools=kw["tools"],
                                           language=kw["language"], voice=kw["voice"],
                                           transcription_languages=kw["transcription_languages"])
            return self.provider

        self.s = vs.VoiceSession(page=self.page, settings=self.settings, gateway=self.gw, provider_factory=factory,
                                 tick_seconds=3600, clock=self.clock, watch_sleep=self.st.sleep, relay_sleep=self.tick)
        vs.PLAYBACK_FALLBACK_SECONDS = 0.01

    async def tick(self, d):
        self.clock.t += d
        await asyncio.sleep(0)

    async def asyncTearDown(self):
        await self.s.close()
        self.tmp.cleanup()

    async def start(self):
        await self.s.handle_text({"t": "start", "provider": "openai", "sessionKey": tr.SESSION_KEY})
        await tr.settle()

    async def until(self, cond, n=200):
        for _ in range(n):
            if cond():
                return True
            await asyncio.sleep(0.01)
        return False

    async def utterance(self, item, text, call_id, rid):
        """Owner speech, final transcript, then the model's relay call in a response that ends."""
        s = self.sock
        s.feed(ev.mk("input_audio_buffer.speech_started", audio_start_ms=0, item_id=item))
        s.feed(ev.user_delta(item, text[:6]))
        s.feed(ev.user_delta(item, text[6:]))
        s.feed(ev.mk("input_audio_buffer.speech_stopped", audio_end_ms=1, item_id=item))
        s.feed(ev.user_done(item, text))
        s.feed(ev.created(rid))
        s.feed(ev.call(call_id, args="{}"))
        s.feed(ev.done(rid))

    async def test_start_uses_openai_and_the_session_update_goes_out_first(self):
        await self.start()
        self.assertEqual(self.page.of("state")[-1]["provider"], "openai")
        self.assertEqual(types(self.sock)[0], "session.update")
        self.assertEqual(vs.USAGE_KEYS["openai"], "openai/gpt-realtime-2.1")

    async def test_missing_key_is_refused_with_the_provider_named(self):
        self.settings.delete_key("openai")
        await self.s.handle_text({"t": "start", "provider": "openai", "sessionKey": tr.SESSION_KEY})
        self.assertIn("no API key set for openai", self.page.of("error")[-1]["message"])

    async def test_relay_then_overlapping_summary_makes_one_answer_and_the_next_utterance_still_works(self):
        await self.start()
        self.st.states = [{"running": False, "total": 7, "last_assistant": "Listed 16 entries."}]
        await self.utterance("u1", "List the files in the current folder.", "c1", "r1")
        self.assertTrue(await self.until(lambda: self.gw.sent), "relayed")
        self.assertEqual(self.gw.sent, [(tr.FOCUS, "List the files in the current folder.")])
        self.assertTrue(await self.until(lambda: "function_call_output" in json.dumps(self.sock.sent_json())))
        # the tool output is answered by one response.create; the model is mid-answer (r2) when the summary item arrives
        self.assertTrue(await self.until(lambda: types(self.sock).count("response.create") == 1))
        self.sock.feed(ev.created("r2"))
        await asyncio.sleep(0.02)
        await self.s._announce(vs.Announcement("done", "t", "Listed 16 entries."))
        self.assertTrue(await self.until(lambda: any("[SESSION EVENT]" in json.dumps(m) for m in self.sock.sent_json())),
                        "summary item sent")
        await self.s.handle_text({"t": "playback", "idle": True})
        await asyncio.sleep(0.05)
        self.assertEqual(types(self.sock).count("response.create"), 1, "never a second open response")
        self.sock.feed(ev.done("r2"))
        self.assertTrue(await self.until(lambda: types(self.sock).count("response.create") == 2))
        await asyncio.sleep(0.05)
        self.assertEqual(types(self.sock).count("response.create"), 2, "one more answer, for the summary")
        self.sock.feed(ev.created("r3"))
        self.sock.feed(ev.done("r3"))
        # next utterance is relayed as usual
        self.st.states = [{"running": False, "total": 9, "last_assistant": "Done."}]
        await self.utterance("u2", "Thanks, now stop it.", "c2", "r4")
        self.assertTrue(await self.until(lambda: len(self.gw.sent) == 2))
        self.assertEqual(self.gw.sent[1][1], "Thanks, now stop it.")

    async def test_duplicate_transcript_events_relay_one_message(self):
        await self.start()
        done = ev.user_done("u1", "Open the settings page please.")
        self.sock.feed(ev.user_delta("u1", "Open the"))
        self.sock.feed(done)
        self.sock.feed(dict(done))
        self.sock.feed(ev.user_done("u1", "Open the settings page please."))
        self.sock.feed(ev.created("r1"))
        self.sock.feed(ev.call("c1", args="{}"))
        self.sock.feed(ev.done("r1"))
        self.assertTrue(await self.until(lambda: self.gw.sent))
        await asyncio.sleep(0.1)
        self.assertEqual(self.gw.sent, [(tr.FOCUS, "Open the settings page please.")])

    async def _cleanup_run(self, http):
        self.settings.update_config({"improvePrompts": True})
        self.s._cleanup_http = http
        await self.start()
        with self.assertLogs("voice-mode", level="INFO") as cm:
            self.sock.feed(ev.user_done("u1", "uh open the the settings page"))
            self.sock.feed(ev.created("r1"))
            self.sock.feed(ev.call("c1", args="{}"))
            self.sock.feed(ev.done("r1"))
            self.assertTrue(await self.until(lambda: self.gw.sent))
        return "\n".join(cm.output)

    async def test_cleanup_without_anthropic_key_sends_spoken_words_and_logs_the_token(self):
        calls = []

        async def http(*a):
            calls.append(a)
            return 200, {}

        log = await self._cleanup_run(http)
        self.assertEqual(calls, [])
        self.assertEqual(self.gw.sent, [(tr.FOCUS, "uh open the the settings page")])
        self.assertIn("prompt cleanup: provider=openai rewritten=no", log)
        self.assertIn("fallback=no_anthropic_key", log)

    async def test_cleanup_with_anthropic_key_uses_it_not_the_openai_key_and_records_usage(self):
        self.settings.set_key("anthropic", AKEY)
        seen = []

        async def http(method, url, headers, body, timeout):
            seen.append((url, headers))
            return 200, {"content": [{"type": "text", "text": "Open the settings page."}],
                         "usage": {"input_tokens": 50, "output_tokens": 5}}

        log = await self._cleanup_run(http)
        self.assertEqual(self.gw.sent, [(tr.FOCUS, "Open the settings page.")])
        self.assertEqual(seen[0][0], "https://api.anthropic.com/v1/messages")
        self.assertEqual(seen[0][1]["x-api-key"], AKEY)
        self.assertNotIn(KEY, json.dumps(seen))
        self.assertIn("provider=openai rewritten=yes", log)
        self.assertNotIn("settings page", log)
        b = self.settings.usage_data()["days"][self.settings._today()]["anthropic/claude-haiku-5-5"]
        self.assertEqual(b["tokens"]["input"], {"TEXT": 50})
        self.assertIsNotNone(pricing.cost("anthropic/claude-haiku-5-5", b)["usd"])

    async def test_usage_is_priced_per_response_and_logged_without_text(self):
        await self.start()
        with self.assertLogs("voice-mode", level="INFO") as cm:
            self.sock.feed(ev.done("r1", usage_=UsageAndPricingTests.RAW))
            self.sock.feed(ev.done("r2", usage_=UsageAndPricingTests.RAW))
            self.assertTrue(await self.until(lambda: len(self.page.of("turn_complete")) >= 2))
        b = self.settings.usage_data()["days"][self.settings._today()]["openai/gpt-realtime-2.1"]
        self.assertEqual(b["turns"], 2)
        self.assertEqual(b["tokens"]["input"], {"TEXT": 110, "AUDIO": 26})
        self.assertEqual(b["tokens"]["cached"], {"TEXT": 128})
        self.assertEqual(b["tokens"]["output"], {"TEXT": 60, "AUDIO": 182})
        self.assertIsNotNone(pricing.cost("openai/gpt-realtime-2.1", b)["usd"])
        self.assertNotIn(KEY, "\n".join(cm.output))

    async def test_connect_failure_names_the_exception_class_and_status(self):
        class InvalidStatus(Exception):
            pass

        async def refuse(url, headers):
            raise InvalidStatus("server rejected WebSocket connection: HTTP 401")

        def factory(name, **kw):
            return OpenAIProvider(api_key=kw["api_key"], connector=refuse, instructions_for=kw["instructions_for"], tools=kw["tools"])

        s = vs.VoiceSession(page=self.page, settings=self.settings, gateway=self.gw, provider_factory=factory, tick_seconds=3600)
        await s.handle_text({"t": "start", "provider": "openai"})
        msg = self.page.of("error")[-1]["message"]
        self.assertIn("could not connect to openai: InvalidStatus", msg)
        self.assertIn("HTTP 401", msg)
        self.assertNotIn(KEY, msg)


if __name__ == "__main__":
    unittest.main()
