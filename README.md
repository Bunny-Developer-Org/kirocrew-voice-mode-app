# Voice Mode for KiroCrew

A KiroCrew App that adds a duplex voice conversation to a KiroCrew session. You talk to a realtime voice model (Gemini Live, Grok Voice or OpenAI Realtime). Your words are relayed to the current session as a prompt, cleaned up first, and the voice model speaks short summaries of what the session does.

> **Status: early release.** Version 0.2.0 (see the [changelog](CHANGELOG.md)). See [Status](#status) for what has been verified live and what has not.

See the [roadmap](ROADMAP.md) for planned work.

## Demo video

[![Voice Mode demo video, click to play](docs/media/voice-mode-promo-poster.png)](docs/media/voice-mode-promo.mp4)

[Watch the 35-second demo (MP4, 3.2 MB)](docs/media/voice-mode-promo.mp4). GitHub plays it in its file viewer; it does not play inline in the README.

*Not a live recording. The session shots are privacy-edited captures of the real KiroCrew UI (the folder path is blurred), the provider and title cards are drawn, and the spoken lines are Gemini Live and Grok Voice model voices reading a script.*

## More than "talk to your sessions"

Click Talk in a session's composer bar and speak. Two things set Voice Mode apart:

1. **Your words become a clear prompt.** What you say is rewritten on the fly before it reaches the session. Fillers ("uhm", "eee"), false starts and greetings are removed, an obvious mishearing is fixed when the intended word is certain, and your meaning, names, paths, numbers and language are kept. **Improve my prompts** is on by default. If the rewrite fails or takes longer than 2.5 s, your exact words are sent instead. The Voice panel shows what was sent ("Sent as: ..." or "(sent as spoken)").
2. **Short spoken summaries, not read-outs.** When the session's agent finishes, needs an approval, or fails, Voice does not read the output aloud. It says one or two short sentences with what matters (one short sentence for an approval or an error).

*Not yet tested against live Gemini, Grok or OpenAI:* the rewrite and the spoken summaries are read from the code and prompts (`backend/prompt_cleanup.py`, `backend/voice_session.py`). The models' actual wording has not been checked live. See [Status](#status).

## How it looks

The Talk button in a KiroCrew session window, in three states:

| Idle | Speaking | Hearing you |
|---|---|---|
| ![Talk button, idle](docs/images/talk-idle.png) | ![Talk button, speaking](docs/images/talk-speaking.png) | ![Talk button, hearing you](docs/images/talk-hearing.png) |

*Real screenshots, cropped to the Talk button at the bottom of the session composer. The chip text and colour show the voice state (green while voice runs). The connecting and error states are not captured here.*

## Features

- Realtime two-way voice with **Gemini** (`gemini-4-live`), **Grok** (`grok-voice-3.0`) or **OpenAI** (`gpt-realtime-2.1`). Gemini is the default provider. The OpenAI provider is new and has never run against the live API (no key was available): see [Status](#status).
- **Relay mode.** The voice model does not answer for the session. Your own transcribed utterance becomes the session prompt. The voice model only names a stored utterance (`relay_user_request`); it never supplies prompt text.
- **Improve my prompts** (Settings, on by default). Before sending, one short call to a small text model (Gemini `gemini-3.5-flash-lite` with your Gemini key, Grok `grok-4.20-0309-non-reasoning` with your xAI key, and for the OpenAI provider Anthropic `claude-haiku-5-5` with a separate Anthropic key) turns your spoken words into a clear prompt. It removes fillers and keeps every request, name, path and number. It sees only what you said: no session text, no voice-model output, no history. If it fails or takes longer than 2.5 s, your words are sent exactly as spoken. The Voice panel then shows "Sent as: ..." or "(sent as spoken)" under your line. Turn it off to always send your words exactly as spoken. **Privacy:** with the OpenAI provider this text goes to Anthropic, not OpenAI, and needs an Anthropic API key in Settings; without that key the step is skipped and your words are sent as spoken (the log says `fallback=no_anthropic_key`). Anthropic does not train on API inputs and outputs by default ([Anthropic privacy centre](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training)). Its tokens are counted in the usage estimate.
- **Session watcher.** After a relay, the app polls the session and announces when the turn is done, when a tool approval is waiting, or when an error occurs. It only announces approvals and never answers them.
- **Talk chip** in the session composer (focus-session mode): steers only the session it is attached to, unless "allow other sessions" is on.
- **Voice panel tab** with the live transcript and send confirmation card.
- Optional click-gated sends: with `confirmBeforeSending` on, a relay waits for a click in the Voice panel.
- Input-language hints for transcription (default `en-US` plus `pl-PL`), spoken-language following, headset or speakers audio mode.
- Idle timeout (default 3 min) and daily cap (default 60 min), plus a local per-provider usage and cost estimate in Settings (an estimate from a dated price table, not a bill).

## How it works

![Relay flow from spoken request to spoken summary](docs/images/relay-flow.svg)

*Illustration: From your spoken request to a short spoken summary, with the focus-session lock and optional click-confirm. Hand-drawn SVG layout sketch, not a screenshot. Text such as "Your spoken request" and "Agent reply" is placeholder.*

1. You speak. The voice provider transcribes your words.
2. The voice model decides the utterance is meant for the session and calls `relay_user_request`. That call names the utterance and carries no text.
3. With **Improve my prompts** on, the app sends your transcript, and nothing else, to a small text model for cleanup. Off, or on failure, your words go as spoken.
4. The app posts the prompt into the session as your message ("Sent by the Voice Mode app"). The click-confirm card shows it first if you turned that on.
5. The app watches the session and, at a quiet moment, has the voice give a short summary when the agent finishes, waits for an approval, or fails.

## Architecture

![Voice Mode architecture](docs/images/architecture.svg)

*Illustration: Page, loopback WebSocket with ticket, app backend, realtime provider and gateway chat API. Hand-drawn SVG layout sketch, not a screenshot. Text such as "Your spoken request" and "Agent reply" is placeholder.*

Text version:


```
browser page (ui/dist)  <-- loopback WebSocket + single-use ticket -->  backend (own process, aiohttp, 127.0.0.1)
        |                                                                   |
 KiroCrew proxy (signed requests)                                           +--> Gemini / Grok / OpenAI realtime WebSocket (wss)
                                                                            +--> KiroCrew gateway chat API
```

- `app.json`: manifest. The backend is its own Python process (`backend/main.py`) with a signed-principal proxy and `credentialMasks: ["secrets/"]`.
- `backend/main.py`: HTTP routes (`/health`, signed `/api/*`) and the loopback `/ws`.
- `backend/auth.py`: proxy signature check, principal claim, 30 s single-use WebSocket tickets, Origin check.
- `backend/gateway.py`: app-token exchange plus the only three gateway calls: list sessions (`GET /api/chat/slots`), read one session, send one turn (`POST /api/chat`). There is no approval, question-card or agent call.
- `backend/broker.py`: voice tool surface. Session text is scrubbed, clipped and fenced before the model sees it.
- `backend/relay.py`, `backend/watcher.py`: relay of the owner's transcript and the post-relay watcher.
- `backend/voice_session.py`: page-to-provider audio pump, idle and daily-cap watchdog, test-tone mode.
- `backend/providers/`: Gemini, Grok and OpenAI adapters. `backend/settings.py`, `usage.py`, `pricing.py`: config, keys, usage.
- `ui/dist/`: hand-written ES modules, session chip, capture and playback audio worklets.

## Requirements

- KiroCrew 0.15.0 or newer (`minKiroCrewVersion` in `app.json`), macOS or Linux (Ubuntu), see [Linux support](#linux-ubuntu-support) (`platform.os` is `["macos", "linux"]`).
- A Gemini API key, a Grok (xAI) API key and/or an OpenAI API key. Improve my prompts with the OpenAI provider also needs an Anthropic API key.
- A microphone. A headset is recommended (see Status for speakers).
- For the tests: Python 3 with `aiohttp` (the Python bundled with KiroCrew has it).

## Install

```
git clone https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app.git
kirocrew app install ./kirocrew-voice-mode-app
```

Run the install from a copy outside a temporary directory. KiroCrew asks for consent in the dashboard: review the requested permissions and trust the app there. `kirocrew app install` also accepts a git URL. Update an installed app with `kirocrew app update` (needs a running gateway).

## Configuration

Open the app's Settings page in the dashboard.

- **API keys.** Paste a Gemini, Grok and/or OpenAI key, and an Anthropic key if you use OpenAI with Improve my prompts. Keys are write-only: the API returns only whether a key is set and its last four characters. They are stored in `secrets/keys.json` (mode 0600) under the app data directory, which KiroCrew masks from agent shells.
- **Settings** (defaults in `backend/settings.py`):

| Setting | Default | Meaning |
|---|---|---|
| `provider` | `gemini` | `gemini`, `grok` or `openai` |
| `language` | `en-US` | Default spoken language (picked by name in Settings) |
| `transcriptionLanguages` | `["pl-PL"]` | Extra input-transcription language hints. Empty means automatic detection |
| `followSpokenLanguage` | `true` | Follow the language you speak |
| `confirmBeforeSending` | `false` | Require a click before a relayed prompt is sent |
| `allowOtherSessions` | `false` | Let the Talk chip steer sessions other than its own |
| `audioOutput` | `headset` | Echo handling: `headset` or `speakers` |
| `outputDeviceId` | empty | Speaker / output device (empty is the system default) |
| `voiceName` | empty | Voice per provider (`gemini`, `grok`, `openai`); empty is the provider default |
| `soundCues` | `true` | Start and end tones |
| `greeting` | `true` | Spoken greeting on a fresh start |
| `idleMinutes` | `3` | Stop after this much silence (1 to 30) |
| `dailyCapMinutes` | `60` | Daily voice minutes cap (1 to 600) |

![Settings page layout](docs/images/settings-layout.svg)

*Illustration: Section layout of the Voice Settings page (Provider and keys, Languages, Audio, Behavior, Usage per model, Diagnostics), with the controls each section holds. Hand-drawn SVG layout sketch, not a screenshot. It shows no real keys or usage numbers.*

## Usage

0. Open the Voice Mode app page. It opens on **Settings**, with a short Getting started list until a key is saved: add a Gemini, Grok or OpenAI key, then pick the provider and your languages. The **Test voice** tab tries your key and microphone. The voice there is not connected to a session and answers on its own.
1. Open a KiroCrew session and click **Talk** in the composer, or open the **Voice** panel tab.
2. Speak. Your utterance is transcribed and sent to the session as the prompt.
3. The voice model gives a short spoken summary and announces when the turn finishes, when an approval is waiting, or on error. Approve in the dashboard yourself.
4. Stop with the chip, or say stop. The session ends on idle timeout or the daily cap.

Relay limits: at most 8 relays per 60 s, 1 s minimum between relays, 2000 characters per utterance, very short or filler-only utterances are skipped.

## Screenshots

The Talk button images above are real screenshots. The architecture, relay-flow and Settings images are illustrations. To add a real Settings or Voice-tab screenshot, take it in your own signed-in dashboard, save it in `docs/images/` and reference it here:

- `docs/images/voice-tab.png`: the Voice panel tab with a short transcript (use a harmless test session).
- `docs/images/settings.png`: the Settings page with API keys not set or masked.

Do not commit screenshots that show real session content or key fragments.

## Security notes

- Backend listens on `127.0.0.1` only. The WebSocket requires the dashboard Origin and a single-use 30 s ticket minted through a signed, owner-session request.
- The app can never approve anything: no approval routes exist in the gateway client, and a test greps for this.
- Tool results are scrubbed, clipped and fenced as untrusted data. A model-invented turn id resolves to nothing.
- API keys are never logged or returned.
- The app needs network access to the vendor realtime endpoints and sends your microphone audio to the provider you pick.

## Linux (Ubuntu) support

Linux (Ubuntu) is declared in `app.json` (`platform.os`), **but it is untested on a Linux desktop**. macOS is the platform the app was built and used on.

Verified on Ubuntu 24.04 in a container (the same checks as CI's ubuntu job): the offline suite (465 tests, 3 skipped parity tests) and the browser UI tests (136), backend start and `/health`, key-file modes (`secrets/` 700, `keys.json` 600), log redaction, and TLS certificate checks. The container was aarch64, CI is x64.

**Not tested on a Linux desktop:** microphone grant, the audio worklets, the output-device picker (`setSinkId`), echo handling, KiroCrew's Linux webview, KiroCrew's Linux Python (`aiohttp`, `websockets`), and live Gemini, Grok and OpenAI calls. If the webview cannot pick an output device, the app shows a notice and plays on the system default output. KiroCrew's own platform validator was not run (it ships only in the macOS app bundle).

Please report Linux issues: [open an issue](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/new/choose) and fill in the operating system field.

## Status

An early release: the main flow works live, several paths are covered only by offline tests.

- **Verified live:** Gemini relay (speech to session prompt and steering) works against a real KiroCrew install.
- **OpenAI Realtime, unverified live:** the whole provider (new, offline tests only): the `gpt-live-transcribe` input transcription inside a speech-to-speech session, Polish speech and transcription, 16 to 24 kHz uplink resampling, the session length limit, and per-response usage accounting. Prompt cleanup for OpenAI calls Anthropic `claude-haiku-5-5` (not yet run against the live Anthropic API: request shape, the 2.5 s timeout with adaptive thinking, and the price row are read from the docs only); see [CHANGELOG.md](CHANGELOG.md).
- **Unverified live:** recent Grok adapter changes, speaker output (echo handling), mid-session language switching, the Gemini, Grok and OpenAI session time limits, and the usage-counter semantics (per turn or cumulative). These paths are covered only by offline tests with fake sockets.
- Gateway slot response shapes are not documented by KiroCrew, so the normalizers read defensively.
- The price table in `backend/pricing.py` is dated 2026-12-04 and flagged stale after 60 days.
- A KiroCrew app POST to `/api/chat` while a session is busy is queued, not a steer.

## Tests

The suite is offline. It needs no API keys, network or microphone.

```
python3 -m unittest discover -s tests -t . -v
```

Use a Python with `aiohttp` (KiroCrew's bundled Python works). `tests/test_store_node.py` also needs `node`. An opt-in parity check imports KiroCrew itself: `VOICE_MODE_PARITY=1 python3 -m unittest tests.test_auth tests.test_manifest`.

## Troubleshooting & logs

- The backend log is `~/.kiro/crew/apps/voice-mode/data/logs/backend.log`. Settings > Diagnostics > Show log location prints the exact path.
- To report a bug, use Settings > Diagnostics > Copy diagnostics for a bug report (or Download .txt), then [open an issue](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/new/choose) and paste the bundle into the form.
- **What is logged:** lifecycle lines (start, stop with signal, crash) with app version and build, error classes, HTTP status and gateway code tokens, vendor close codes, timings, voice state changes, page ids and 8-character session-key suffixes.
- **What is never logged:** API keys or any part of them, tokens, tickets, nonces, cookies, Authorization headers, transcripts or anything you said, session titles and messages, e-mail addresses, device names, your user name, and non-loopback IP addresses.
- **How:** these are kept out at the source. A redaction filter (`backend/redaction.py`) also runs on every log line, on Python warnings, on raw stderr and on the bundle. It removes the saved key values and common key and token shapes, and shows home paths as `~`.

## License

[MIT](LICENSE), copyright 2026 Pawel Gradziel.

Developed proudly with [Kiro](https://kiro.dev).
