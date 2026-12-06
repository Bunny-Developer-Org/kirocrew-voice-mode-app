"""Sound cues: WebAudio only, short, quiet, rising/falling, muted from the uplink, at most one end cue."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "ui" / "dist"
CUES = (DIST / "cues.mjs").read_text()
STORE = (DIST / "voice-store.mjs").read_text()
CLIENT = (DIST / "voice-client.mjs").read_text()

NODE_PROBE = r"""
import { playCue, cueDurationMs, CUE_PEAK_GAIN } from '%s'
const made = []
class Ctx {
  constructor() { this.currentTime = 0; this.state = 'running'; this.destination = {}; this.closed = false; made.push(this) }
  createOscillator() { const o = { freqs: [], frequency: { setValueAtTime: (hz) => o.freqs.push(hz) }, connect() {}, start() {}, stop(t) { o.stopAt = t } }; (this.oscs ||= []).push(o); return o }
  createGain() { const peaks = []; return { gain: { setValueAtTime() {}, linearRampToValueAtTime: (v) => peaks.push(v), peaks }, connect() {} } }
  close() { this.closed = true }
}
const out = {}
for (const k of ['start', 'end']) { const ms = playCue(k, Ctx); const c = made[made.length - 1]; out[k] = { ms, freqs: c.oscs.map((o) => o.freqs[0]), stop: Math.max(...c.oscs.map((o) => o.stopAt)) } }
out.unknown = playCue('nope', Ctx)
out.noCtx = playCue('start', null)
out.peak = CUE_PEAK_GAIN
out.dur = cueDurationMs()
console.log(JSON.stringify(out))
process.exit(0)
"""


class CueModuleTests(unittest.TestCase):
    def test_webaudio_only_no_network_or_assets(self):
        self.assertNotRegex(CUES, r"fetch\(|XMLHttpRequest|https?://|new Audio|\.mp3|\.wav|<audio")
        self.assertIn("createOscillator", CUES)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_cue_behaviour_with_a_fake_audio_context(self):
        r = subprocess.run(["node", "--input-type=module", "-e", NODE_PROBE % (DIST / "cues.mjs").as_uri()],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertLess(o["start"]["ms"], 400)
        self.assertLess(o["end"]["ms"], 400)
        self.assertLess(o["start"]["stop"], 0.4)
        self.assertLessEqual(o["peak"], 0.1)
        self.assertLess(o["start"]["freqs"][0], o["start"]["freqs"][1], "start is rising")
        self.assertGreater(o["end"]["freqs"][0], o["end"]["freqs"][1], "end is falling")
        self.assertEqual((o["unknown"], o["noCtx"]), (0, 0))


class StoreWiringTests(unittest.TestCase):
    def test_start_cue_on_ready_only_once_and_uplink_muted(self):
        self.assertIn("if (e.t === 'state' && e.state === 'listening') startCue()", STORE)
        self.assertIn("if (readyCued || !cuesOn()) return", STORE)
        self.assertIn("client.muteUplink(", STORE)
        self.assertLess(STORE.index("client.muteUplink("), STORE.index("playCue('start', undefined, outDevice())"))

    def test_end_cue_after_mic_release_and_at_most_once(self):
        self.assertIn("if (cueEnded) return", STORE)
        stop = STORE[STORE.index("export function stop("):]
        self.assertLess(stop.index("cleanup()"), stop.index("endCue(false)"))
        self.assertIn("if (readyCued || failed) playCue('end', undefined, outDevice())", STORE)
        # failed starts: exactly the error paths call endCue(true)
        self.assertEqual(len(re.findall(r"endCue\(true\)", STORE)), 3)

    def test_state_reset_per_conversation_and_setting_respected(self):
        self.assertIn("readyCued = false\n  cueEnded = false", STORE)
        self.assertIn("soundCues !== false", STORE)

    def test_client_drops_uplink_while_muted(self):
        self.assertIn("if (performance.now() < this.mutedUntil) return", CLIENT)
        self.assertIn("muteUplink(ms)", CLIENT)


if __name__ == "__main__":
    unittest.main()
