"""Grok transcript events: one turn per item id, no partial or duplicate relay, real-module UI replay."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from backend.providers import base as pb
from backend.providers.grok import GrokProvider
from backend.relay import Turns
from tests import test_relay as tr

ROOT = Path(__file__).resolve().parent.parent


def ev(kind, item, text):
    return json.dumps({"type": f"conversation.item.input_audio_transcription.{kind}", "item_id": item, "transcript": text})


class GrokParseTests(unittest.TestCase):
    def test_item_id_is_carried(self):
        p = GrokProvider(api_key="k" * 20, connector=None, instructions_for=lambda lang: "", tools=[])
        out = p._parse(ev("updated", "msg_003", "Hello, how are"))
        self.assertEqual(out, [pb.Transcript("user", "Hello, how are", final=False, cumulative=True, item_id="msg_003")])
        self.assertTrue(p._parse(ev("completed", "msg_003", "Hello, how are you?"))[0].final)


class TurnsItemTests(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]
        self.turns = Turns(clock=lambda: self.t[0])

    def test_partials_final_late_update_and_repeat_are_one_turn(self):
        for text, final in (("Uh, what's", False), ("Uh, what's your name?", True), ("Uh, what's your name", False)):
            self.turns.on_user_text(text, cumulative=True, final=final, item_id="msg_001")
        self.turns.seal()
        self.turns.on_user_text("Uh, what's your name?", cumulative=True, final=True, item_id="msg_001")
        self.assertEqual([(t.id, t.text, t.final) for t in self.turns.turns], [(1, "Uh, what's your name?", True)])

    def test_relayed_turn_is_never_reopened_or_duplicated(self):
        a = self.turns.on_user_text("Um, alright.", cumulative=True, final=True, item_id="msg_002")
        a.relayed = True
        b = self.turns.on_user_text("Um, alright.", cumulative=True, final=True, item_id="msg_002")
        self.assertIs(a, b)
        self.assertEqual(len(self.turns.turns), 1)
        self.assertIsNone(next((t for t in self.turns.turns if not t.relayed), None))

    def test_new_item_is_a_new_turn_even_without_a_seal(self):
        self.turns.on_user_text("one", cumulative=True, final=True, item_id="a")
        self.turns.on_user_text("two", cumulative=True, item_id="b")
        self.assertEqual([t.text for t in self.turns.turns], ["one", "two"])

    def test_gemini_without_item_id_unchanged(self):
        self.turns.on_user_text("Hi. Do you know")
        self.turns.on_user_text(" what is your name?")
        self.assertEqual([t.text for t in self.turns.turns], ["Hi. Do you know what is your name?"])


class GrokRelayFlowTests(tr.SessionIntegrationTests.__base__):
    """Real VoiceSession: partial + final + late update + repeated final for one item; the session gets ONE message,
    with the final text, and a second relay call for the same utterance sends nothing."""

    asyncSetUp = tr.SessionIntegrationTests.asyncSetUp
    asyncTearDown = tr.SessionIntegrationTests.asyncTearDown
    tick = tr.SessionIntegrationTests.tick
    start = tr.SessionIntegrationTests.start

    async def test_one_send_with_the_final_text(self):
        import asyncio
        await self.start()
        self.st.states = [{"running": False, "total": 7, "last_assistant": "ok"}]
        for kind, text in (("updated", "Uh, what's"), ("updated", "Uh, what's your"), ("completed", "Uh, what's your name?"),
                           ("updated", "Uh, what's your name"), ("completed", "Uh, what's your name?")):
            self.provider.q.put_nowait(pb.Transcript("user", text, final=kind == "completed", cumulative=True, item_id="msg_001"))
        await asyncio.sleep(0.05)
        self.provider.q.put_nowait(pb.ToolCall("c1", "relay_user_request", {}))
        self.provider.q.put_nowait(pb.ToolCall("c2", "relay_user_request", {}))
        for _ in range(60):
            await asyncio.sleep(0.02)
            if len(self.provider.results) >= 2 and self.gw.sent:
                break
        await asyncio.sleep(0.1)
        self.assertEqual(self.gw.sent, [(tr.FOCUS, "Uh, what's your name?")])
        self.assertEqual(len(self.s._turns.turns), 1)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TranscriptNodeTests(unittest.TestCase):
    def test_real_store_replay_and_provider_save(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "transcript_check.mjs")], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("transcript checks ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
