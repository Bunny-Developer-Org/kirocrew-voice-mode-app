# Voice Mode (spike)

A KiroCrew App: a realtime voice model (Gemini 4 Live or Grok Voice 3.0) that reads and steers your sessions.
Spike code for the plan in `/tmp/kirocrew-voice-opus-plan.md`. Not for distribution.

```
app.json                 manifest (own-process backend, signedPrincipal, credentialMasks secrets/)
backend/main.py          aiohttp: /health, signed /api/*, loopback /ws (Origin + single-use ticket)
backend/auth.py          proxy v2 signature, principal claim, tickets, Origin check
backend/settings.py      config.json + masked secrets/keys.json (0600), usage counter
backend/gateway.py       app-token exchange + the only 3 gateway calls (list, read, send)
backend/broker.py        voice tools, fencing/clipping/scrub, click-gated pending send
backend/voice_session.py page <-> provider pump, idle/daily-cap watchdog, test-tone mode
backend/providers/       gemini.py, grok.py (fake-socket tested), base.py
ui/dist/                 hand-written ESM page, session chip, capture/playback worklets
tests/                   unittest suites, offline
```

Run the tests (needs `aiohttp`; the KiroCrew bundled Python has it):

```
PY=/Applications/KiroCrew.app/Contents/Resources/backend-dist/kirocrew-backend-arm64/bin/python3.12
$PY -m unittest discover -s tests -t . -v
VOICE_MODE_PARITY=1 $PY -m unittest tests.test_auth tests.test_manifest   # opt-in: imports kiro_crew
```

Security rules (mandatory, each has tests): no approval routes; tool results are scrubbed, clipped and fenced;
`send_instruction` only creates a pending send, released by a trusted page click carrying a nonce the model never sees;
API keys are write-only and never logged or returned. See `docs/spike-log.md` and the spike report.
