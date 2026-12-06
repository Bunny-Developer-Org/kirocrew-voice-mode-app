import asyncio
import base64
import json
import unittest

from backend.broker import TOOL_DECLARATIONS
from backend.providers import base as pb
from backend.providers.gemini import ENDPOINT as GEM_URL, GeminiProvider
from backend.providers.grok import GrokProvider
from tests.fakes import FakeConnectionClosed, FakeConnector, FakeSocket

KEY = "AIzaSyTESTKEY0123456789abcdefghij"


def instr(lang):
    return f"instructions[{lang}]"


async def take(gen, n, timeout=2):
    out = []
    async def run():
        async for ev in gen:
            out.append(ev)
            if len(out) >= n:
                return
    await asyncio.wait_for(run(), timeout)
    return out


class GeminiTests(unittest.IsolatedAsyncioTestCase):
    def make(self, *socks, **kw):
        conn = FakeConnector(*socks)
        p = GeminiProvider(api_key=KEY, connector=conn, instructions_for=instr, tools=TOOL_DECLARATIONS, **kw)
        return p, conn

    async def test_setup_message_and_key_placement(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, conn = self.make(s, voice="Puck")
        await p.connect()
        url, headers = conn.calls[0]
        self.assertEqual(url, GEM_URL)
        self.assertNotIn(KEY, url)
        self.assertEqual(headers, {"x-goog-api-key": KEY})
        setup = s.sent_json()[0]["setup"]
        self.assertEqual(setup["model"], "models/gemini-4-live")
        gc = setup["generationConfig"]
        self.assertEqual(gc["responseModalities"], ["AUDIO"])
        self.assertEqual(gc["speechConfig"]["languageCode"], "en-US")
        self.assertEqual(gc["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], "Puck")
        self.assertNotIn("thinkingConfig", json.dumps(setup), "fast mode: no thinking_level")
        self.assertEqual(setup["systemInstruction"]["parts"][0]["text"], "instructions[en-US]")
        self.assertIn("inputAudioTranscription", setup)
        self.assertIn("outputAudioTranscription", setup)
        self.assertIn("sessionResumption", setup)
        self.assertIn("contextWindowCompression", setup)
        decls = {d["name"]: d for d in setup["tools"][0]["functionDeclarations"]}
        self.assertEqual(set(decls), {t["name"] for t in TOOL_DECLARATIONS})
        self.assertEqual(decls["get_status"]["behavior"], "NON_BLOCKING")
        for name in ("send_instruction", "cancel_pending", "set_language", "stop_listening"):
            self.assertEqual(decls[name]["behavior"], "BLOCKING", name)
        self.assertNotIn("parameters", decls["list_sessions"])  # empty schema is omitted

    async def test_schema_field_can_switch_to_parameters_json_schema(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, _ = self.make(s, schema_field="parametersJsonSchema")
        await p.connect()
        decls = {d["name"]: d for d in s.sent_json()[0]["setup"]["tools"][0]["functionDeclarations"]}
        self.assertIn("parametersJsonSchema", decls["get_status"])
        self.assertNotIn("parameters", decls["get_status"])

    async def test_no_audio_before_setup_complete_or_during_reconnect(self):
        s1 = FakeSocket([{"setupComplete": {}}])
        s2 = FakeSocket()
        p, _ = self.make(s1, s2)
        await p.send_audio(b"\x00\x01")  # not connected yet: dropped, no error
        await p.connect()
        await p.send_audio(b"\x00\x01")
        self.assertEqual(sum(1 for m in s1.sent_json() if "realtimeInput" in m), 1)
        # reconnect: setupComplete is delayed; audio sent meanwhile must be dropped
        recon = asyncio.create_task(p.reconnect())
        await asyncio.sleep(0.01)
        await p.send_audio(b"\x00\x01")
        self.assertEqual([m for m in s2.sent_json() if "realtimeInput" in m], [])
        s2.feed({"setupComplete": {}})
        await asyncio.wait_for(recon, 2)
        await p.send_audio(b"\x00\x01")
        self.assertEqual(len([m for m in s2.sent_json() if "realtimeInput" in m]), 1)
        self.assertIn("setup", s2.sent_json()[0], "setup is the first frame on the new socket")
        await p.close()

    async def test_connect_fails_without_setup_complete(self):
        s = FakeSocket()
        s._q.put_nowait(json.dumps({"other": 1}))
        await s.close()
        p, _ = self.make(s)
        with self.assertRaises(ConnectionError):
            await p.connect()

    async def test_audio_and_tool_response_frames(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, _ = self.make(s)
        await p.connect()
        await p.send_audio(b"\x01\x02" * 4)
        msg = s.sent_json()[-1]["realtimeInput"]["audio"]
        self.assertEqual(base64.b64decode(msg["data"]), b"\x01\x02" * 4)
        self.assertEqual(msg["mimeType"], "audio/pcm;rate=16000")
        await p.send_tool_result("c1", "get_status", {"ok": 1}, scheduling="WHEN_IDLE")
        fr = s.sent_json()[-1]["toolResponse"]["functionResponses"][0]
        self.assertEqual(fr, {"id": "c1", "name": "get_status", "response": {"result": {"ok": 1}, "scheduling": "WHEN_IDLE"}})
        await p.send_tool_result("c2", "send_instruction", {"x": 1})
        self.assertNotIn("scheduling", s.sent_json()[-1]["toolResponse"]["functionResponses"][0]["response"])

    async def test_server_messages_become_events(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, _ = self.make(s)
        await p.connect()
        pcm = base64.b64encode(b"\x00\x01\x02\x03").decode()
        s.feed({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": pcm}}]},
                                  "inputTranscription": {"text": "hello"}, "outputTranscription": {"text": "hi"}}})
        s.feed({"serverContent": {"interrupted": True}})
        s.feed({"serverContent": {"turnComplete": True}})
        s.feed({"toolCall": {"functionCalls": [{"id": "c9", "name": "get_status", "args": {"session": "a"}}]}})
        s.feed({"toolCallCancellation": {"ids": ["c9"]}})
        s.feed({"goAway": {"timeLeft": "30s"}})
        s.feed({"sessionResumptionUpdate": {"newHandle": "h1", "resumable": True}})
        s.feed(json.dumps({"serverContent": {"outputTranscription": {"text": "bytes-framed"}}}).encode())  # JSON in a binary frame
        evs = await take(p.events(), 10)
        kinds = [type(e).__name__ for e in evs]
        self.assertEqual(kinds, ["AudioOut", "Transcript", "Transcript", "Interrupted", "TurnComplete", "ToolCall",
                                 "ToolCancel", "GoAway", "Resumable", "Transcript"])
        self.assertEqual(evs[0].pcm, b"\x00\x01\x02\x03")
        self.assertEqual((evs[1].role, evs[1].text), ("user", "hello"))
        self.assertEqual((evs[5].call_id, evs[5].name, evs[5].args), ("c9", "get_status", {"session": "a"}))
        self.assertEqual(evs[8].handle, "h1")
        await p.close()

    async def test_garbage_is_ignored(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, _ = self.make(s)
        await p.connect()
        s.feed("not json")
        s.feed({"serverContent": {"outputTranscription": {"text": "ok"}}})
        evs = await take(p.events(), 1)
        self.assertEqual(evs[0].text, "ok")
        await p.close()

    async def test_language_switch_via_context_update(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, _ = self.make(s)
        await p.connect()
        self.assertEqual(await p.update_language("pl-PL"), "context_update")
        self.assertEqual(s.sent_json()[-1], {"contextUpdate": {"systemInstruction": {"parts": [{"text": "instructions[pl-PL]"}]}}})

    async def test_reconnect_resumes_with_handle_and_new_language(self):
        s1 = FakeSocket([{"setupComplete": {}}])
        s2 = FakeSocket([{"setupComplete": {}}])
        p, conn = self.make(s1, s2, language_method="reconnect")
        await p.connect()
        s1.feed({"sessionResumptionUpdate": {"newHandle": "H", "resumable": True}})
        evs = p.events()
        first = await take(evs, 1)
        self.assertEqual(first[0].handle, "H")
        task = asyncio.create_task(take(evs, 1))
        self.assertEqual(await p.update_language("pl-PL"), "reconnect")
        self.assertTrue(s1.closed)
        setup = s2.sent_json()[0]["setup"]
        self.assertEqual(setup["sessionResumption"], {"handle": "H"})
        self.assertEqual(setup["generationConfig"]["speechConfig"]["languageCode"], "pl-PL")
        s2.feed({"serverContent": {"outputTranscription": {"text": "after swap"}}})
        got = await asyncio.wait_for(task, 2)
        self.assertEqual(got[0].text, "after swap", "event stream continues over the new socket")
        await p.close()

    async def test_close_ends_stream_with_closed_event(self):
        s = FakeSocket([{"setupComplete": {}}])
        p, _ = self.make(s)
        await p.connect()
        task = asyncio.create_task(take(p.events(), 1))
        await asyncio.sleep(0)
        await p.close()
        evs = await asyncio.wait_for(task, 2)
        self.assertIsInstance(evs[0], pb.Closed)


class GrokTests(unittest.IsolatedAsyncioTestCase):
    def make(self, *socks, **kw):
        conn = FakeConnector(*socks)
        return GrokProvider(api_key="xai-" + "K" * 30, connector=conn, instructions_for=instr, tools=TOOL_DECLARATIONS, **kw), conn

    async def test_connect_url_header_and_session_update(self):
        s = FakeSocket()
        p, conn = self.make(s)
        await p.connect()
        url, headers = conn.calls[0]
        self.assertEqual(url, "wss://api.x.ai/v1/realtime?model=grok-voice-3.0")
        self.assertTrue(headers["Authorization"].startswith("Bearer xai-"))
        self.assertNotIn("xai-", url)
        sess = s.sent_json()[0]
        self.assertEqual(sess["type"], "session.update")
        se = sess["session"]
        self.assertEqual(se["turn_detection"], {"type": "server_vad"})
        self.assertEqual(se["resumption"], {"enabled": True})
        self.assertEqual(se["reasoning"], {"effort": "none"})
        self.assertEqual(se["audio"]["input"], {"format": {"type": "audio/pcm", "rate": 16000}, "transport": "binary",
                                                "transcription": {"model": "grok-transcribe"}})
        self.assertEqual(se["audio"]["output"], {"format": {"type": "audio/pcm", "rate": 24000}, "transport": "binary"})
        names = {t["name"] for t in se["tools"]}
        self.assertEqual(names, {t["name"] for t in TOOL_DECLARATIONS})
        self.assertTrue(all(t["type"] == "function" and "parameters" in t for t in se["tools"]))

    async def test_audio_dropped_while_reconnecting(self):
        s1, s2 = FakeSocket(), FakeSocket()
        p, _ = self.make(s1, s2)
        await p.connect()
        await p.reconnect()
        await p.send_audio(b"\x01\x02")
        self.assertEqual(s2.sent[-1:], [b"\x01\x02"])
        p._ready = False
        await p.send_audio(b"\x03\x04")
        self.assertNotIn(b"\x03\x04", s2.sent)
        await p.close()

    async def test_send_failure_propagates_to_the_caller(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        s.fail_send = FakeConnectionClosed("closed")
        with self.assertRaises(FakeConnectionClosed):
            await p.send_audio(b"\x00\x01")

    async def test_binary_audio_both_ways(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        await p.send_audio(b"\x05\x06")
        self.assertEqual(s.sent[-1], b"\x05\x06")
        s.feed(b"\x09\x0a")
        evs = await take(p.events(), 1)
        self.assertEqual(evs[0].pcm, b"\x09\x0a")
        await p.close()

    async def test_events_mapping(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        s.feed({"type": "conversation.created", "conversation": {"id": "conv-1"}})
        s.feed({"type": "input_audio_buffer.speech_started"})
        s.feed({"type": "response.output_audio_transcript.delta", "delta": "hel"})
        s.feed({"type": "conversation.item.input_audio_transcription.updated", "transcript": "how are"})
        s.feed({"type": "conversation.item.input_audio_transcription.completed", "transcript": "how are you"})
        s.feed({"type": "response.done"})
        s.feed({"type": "error", "error": {"message": "bad thing"}})
        s.feed({"type": "something.unknown"})
        evs = await take(p.events(), 7)
        self.assertEqual([type(e).__name__ for e in evs], ["Resumable", "Interrupted", "Transcript", "Transcript", "Transcript", "TurnComplete", "ProviderError"])
        self.assertTrue(evs[3].cumulative and not evs[3].final)
        self.assertTrue(evs[4].final)
        await p.close()

    async def test_parallel_tool_calls_wait_for_all_outputs_and_playback(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        for cid in ("a", "b"):
            s.feed({"type": "response.function_call_arguments.done", "name": "get_status", "call_id": cid, "arguments": json.dumps({"session": "x"})})
        evs = await take(p.events(), 2)
        self.assertEqual([e.call_id for e in evs], ["a", "b"])
        self.assertEqual(evs[0].args, {"session": "x"})
        await p.send_tool_result("a", "get_status", {"v": 1})
        await p.playback_idle()
        self.assertNotIn("response.create", [m["type"] for m in s.sent_json()], "must wait for ALL outputs")
        await p.send_tool_result("b", "get_status", {"v": 2})
        self.assertNotIn("response.create", [m["type"] for m in s.sent_json()], "must wait for playback to drain")
        await p.playback_idle()
        types = [m["type"] for m in s.sent_json()]
        self.assertEqual(types[-3:], ["conversation.item.create", "conversation.item.create", "response.create"][-3:])
        self.assertEqual(types.count("response.create"), 1)
        self.assertEqual(types[-1], "response.create")
        item = [m for m in s.sent_json() if m["type"] == "conversation.item.create"][0]["item"]
        self.assertEqual((item["type"], item["call_id"], json.loads(item["output"])), ("function_call_output", "a", {"v": 1}))
        await p.playback_idle()
        self.assertEqual([m["type"] for m in s.sent_json()].count("response.create"), 1, "no duplicate continue")
        await p.close()

    async def test_malformed_tool_arguments_become_empty_args(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        s.feed({"type": "response.function_call_arguments.done", "name": "list_sessions", "call_id": "z", "arguments": "{not json"})
        evs = await take(p.events(), 1)
        self.assertEqual(evs[0].args, {})
        await p.close()

    async def test_non_string_tool_arguments_do_not_kill_the_event_stream(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        s.feed({"type": "response.function_call_arguments.done", "name": "list_sessions", "call_id": "z",
                "arguments": {"x": 1}})
        s.feed({"type": "response.done"})
        evs = await take(p.events(), 2)
        self.assertEqual([type(e).__name__ for e in evs], ["ToolCall", "TurnComplete"])
        self.assertEqual(evs[0].args, {"x": 1})
        await p.close()

    async def test_language_hint_only_for_listed_languages(self):
        s = FakeSocket()
        p, _ = self.make(s)
        await p.connect()
        self.assertEqual(await p.update_language("de-DE"), "hint+instructions")
        audio = s.sent_json()[-1]["session"]["audio"]
        self.assertEqual(audio["input"]["transcription"], {"model": "grok-transcribe", "language_hint": "de"})
        # the whole block is resent so a shallow replace on the server cannot reset format/transport
        self.assertEqual(audio["input"]["transport"], "binary")
        self.assertEqual(audio["input"]["format"], {"type": "audio/pcm", "rate": 16000})
        self.assertEqual(audio["output"]["transport"], "binary")
        self.assertEqual(await p.update_language("pt-BR"), "hint+instructions")
        self.assertEqual(s.sent_json()[-1]["session"]["audio"]["input"]["transcription"]["language_hint"], "pt-BR")
        self.assertEqual(await p.update_language("pl-PL"), "instructions")  # Polish is not in the documented list
        self.assertNotIn("audio", s.sent_json()[-1]["session"])
        self.assertEqual(s.sent_json()[-1]["session"]["instructions"], "instructions[pl-PL]")

    async def test_reconnect_passes_conversation_id(self):
        s1, s2 = FakeSocket(), FakeSocket()
        p, conn = self.make(s1, s2)
        await p.connect()
        s1.feed({"type": "conversation.created", "conversation": {"id": "conv-7"}})
        evs = p.events()
        await take(evs, 1)
        task = asyncio.create_task(take(evs, 1))
        await p.reconnect()
        self.assertTrue(conn.calls[1][0].endswith("&conversation_id=conv-7"))
        s2.feed({"type": "response.done"})
        self.assertIsInstance((await asyncio.wait_for(task, 2))[0], pb.TurnComplete)
        await p.close()


if __name__ == "__main__":
    unittest.main()
