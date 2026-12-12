# Changelog

All notable changes to Voice Mode are documented in this file. The format follows the KiroCrew changelog: one `## [X.Y.Z] - YYYY-MM-DD` section per release, newest first, with `###` groups under it. `RELEASING.md` describes how a release is cut.

## [Unreleased]

## [0.3.0] - 2026-12-12

Voice Mode adds OpenAI Realtime as a third voice provider, restyles the Settings and Test voice tabs to match KiroCrew's own Settings pages, declares Linux (Ubuntu) support, and adds an automatic browser UI test suite.

### Talk

- **OpenAI Realtime as a third provider** (`gpt-realtime-2.1`, one API key, same features as Gemini and Grok): duplex voice, relay of your words, short spoken summaries, Improve my prompts, usage estimate, redacted logging. New and **not yet tested against the live OpenAI API** (no key was available); the adapter is checked against recorded-shape event sequences on a fake socket.
  - Audio: the page sends 16 kHz, OpenAI accepts only 24 kHz PCM input, so the backend resamples (linear, 3:2). Output is 24 kHz as before.
  - Input transcription uses `gpt-live-transcribe` with your language and the other languages you speak as hints (`languages`; the older `whisper-1` and `gpt-4o-transcribe` are deprecated by OpenAI). If OpenAI refuses the hint, the backend retries once without it.
  - Turns: server VAD; the owner's speech interrupts the answer and the cancelled answer's late audio is dropped. A tool answer or a session summary asks for a response only when nothing is playing and no response is open, so OpenAI's "already has an active response" error does not cause silence.
  - Voices: the 10 documented ones (default `marin`). Languages: OpenAI documents no list, so the picker offers 30 common ISO 639-1 codes, Polish included but unverified.
  - Usage is priced from `response.done` tokens (audio $32 in / $64 out per 1M, text $4 / $24, cached $0.40, fetched 2026-12-07). Cached tokens are now priced when a model lists a cached price.
  - Improve my prompts for OpenAI first used `gpt-4o-mini` (deprecated by OpenAI, shutdown 2027-01-14); it now uses Anthropic `claude-haiku-5-5`, see the entry below.
  - Errors name the class and OpenAI's `type` and `code` token; connect failures name the exception class and HTTP status.
  - Limits: no `conversation.item.truncate` on interruption (the page does not report played milliseconds), and no session resume (a reconnect starts a fresh OpenAI session).
- **Improve my prompts for the OpenAI provider now uses Anthropic `claude-haiku-5-5`** (Messages API over HTTPS; the docs list the id with dashes) instead of the deprecated `gpt-4o-mini`. It needs a separate **Anthropic API key**: a new masked field in Settings, stored and redacted like the other keys, with a note that your spoken words go to Anthropic. With OpenAI selected and no Anthropic key, Settings shows a note, the step is skipped, your words are sent as spoken and the log says `fallback=no_anthropic_key`. Failures log the error class or HTTP status only (`http_401`, `timeout`, `error:ConnectionResetError`), never text. Usage and price rows for the calls appear as "Claude Haiku 5.5 (prompt cleanup)" ($0.10 in / $0.50 out per 1M tokens, fetched 2026-12-07). Gemini and Grok cleanup are unchanged. **Not yet tested against the live Anthropic API.** An Anthropic key alone no longer counts as a voice key for Getting started.

### Settings

- **Settings page restyled** to match KiroCrew's own Settings pages (issue #5): page title and subtitle, a heading above one rounded card per section, rows with the label and an info icon on the left and the control on the right, switches for on/off settings, segmented choices for provider, key tier and echo handling, and rows that stack at narrow widths. Colours come from the host theme tokens only. No setting, route or backend behaviour changed.
- **Test voice tab restyled** to match the Settings page and KiroCrew's own Voice settings: an info callout (icon, wrapped text), a Try your voice card with Provider and Conversation rows (status pill Idle / Connecting / Listening, Start/Stop, muted captions), and Conversation and Diagnostics cards for transcript, microphone, uplink and latency. Same classes and host tokens as Settings, light and dark. No behaviour or backend change; the chip popover and side panel are unchanged. `tests/ui` checks the new structure, token colours, and Start states in both themes.

### Fixes

- **Accessibility and contrast fixes** found by the new UI tests: the saved-key badge, "Saved" note, and Remove button hover had AA contrast below 4.5:1 (the host defines no `--ok-text` or `--danger-text`, so they now mix the host's ok and danger colours with the text colour); disabled buttons dropped to 2.2:1 (now muted text on a flat background); the scrollable usage table is keyboard focusable with a label; React warned about missing keys on the page tabs.

### Other

- **Linux (Ubuntu) is declared** (`platform.os` is now `["macos", "linux"]`). **Untested on a Linux desktop** (microphone, audio worklets, output picker, KiroCrew's Linux webview, live provider calls). Offline tests (465) and browser UI tests (136) pass on Ubuntu 24.04 in a container. The README has a Linux section; CI keeps the ubuntu and macOS legs and the macOS leg now has a 20 minute timeout.
- **Automatic browser UI tests** (`tests/ui`, new CI job `UI tests`): headless Chromium mounts the real `ui/dist/index.mjs` in a fake KiroCrew host and checks Settings and Test voice in light and dark at 1100 px and 390 px: no console errors, no horizontal overflow, axe WCAG 2.x A/AA, Tab reach and focus rings, switch and radio keyboard operation, AA text contrast of buttons, tabs and pills in normal, hover, active, focus and disabled states, masked keys, Getting started. Run locally with `cd tests/ui && npm ci && npx playwright install chromium && npx playwright test`.

### Documentation

- The README highlights prompt improvement and short spoken summaries near the top, documents OpenAI Realtime and Linux (Ubuntu) support, and links to the new `ROADMAP.md`.

## [0.2.0] - 2026-12-06

Voice Mode can now clean up your spoken words into a clear prompt before it sends them to the session, and Grok relays and the Settings page are more reliable.

### Talk

- **Improve my prompts** (Settings, on by default): before your words go to the session, one short call to a small text model of the same provider turns them into a clear prompt. It removes fillers and greetings and keeps every request, name, path and number. The models are Gemini `gemini-3.5-flash-lite` and Grok `grok-4.20-0309-non-reasoning`. The call sees only your transcript, never the session or the voice model's output, and the voice model still cannot write a prompt. If the call fails, returns something odd or takes longer than 2.5 s, your words are sent exactly as spoken. The Voice panel shows "Sent as: ..." under your line, or "(sent as spoken)". The confirm card, if you use it, shows the rewrite. backend.log records only whether it was rewritten, the latency and the fallback reason, never the text. The calls' tokens appear in the usage estimate.

### Settings

- **Settings is the main page**: the Voice Mode app page now opens on Settings. Until an API key is saved, Settings starts with a short Getting started list: add a key, pick provider and languages, then click Talk in a session's composer bar. After a key is saved it collapses to one line with a "Show getting started" link.
- **Test voice tab**: the old Talk tab is now "Test voice", second. It opens with a line saying it only tries your key and microphone, and that the voice there is not connected to a session. Its mic, time-to-first-audio and today's-minutes readouts stay. `?tab=test` opens it (the old `?tab=talk` still works).

### Fixes

- **Repository moved to the Bunny-Developer-Org organization**: the project now lives at github.com/Bunny-Developer-Org/kirocrew-voice-mode-app. The README clone command, the "open an issue" links in the README, Settings and the diagnostics bundle point to the new address. The app ID, install commands and version are unchanged.
- **Voice no longer goes silent after a relay**: session announcements ("the agent finished", "an approval is waiting", errors) wait for a quiet moment before they go to the voice model. That means the owner is not speaking, the model is not mid-answer and playback has finished, or at most 20 s. Before, an announcement could arrive in the middle of your speech or the model's answer, and Gemini processes that text as a concurrent stream whose turn end it derives from speech. If the model still answers nothing for 15 s while you have spoken for 6 s, Voice Mode reconnects to the provider once a minute, keeping the conversation through the resumption handle.
- **More to see in the log**: backend.log now has an "announcement queued / injected" line (kind, how long it waited), a "voice stats" line once a minute (uplink frames, frames muted by the speakers echo guard, provider events, model turns, announcements, seconds of speech since the last provider event), "stall" and "reconnected" lines, and lines for a provider goAway or an ended provider stream. None of them holds transcript text.
- **No raw paths in backend.log from warnings**: redaction now starts on the first line of the backend process, before the other modules are imported, so a warning printed while a module compiles cannot show your home folder. The "Changing state of started or joined application is deprecated" warning is gone: the stop reason lives in a holder object set before the app starts.
- **Readable buttons on hover**: the selected tab and other primary buttons kept white text on the pale hover background, because the generic `.vm-btn:hover` rule outranked `.vm-btn.primary`. Primary buttons now keep the theme's accent background and accent text on hover, press and focus, with a light inner ring as the hover cue. Other buttons get the subtle hover surface with the normal text colour.
- **Grok transcript lines**: each Grok utterance now shows as one "You:" line that updates in place until its final text. Partial lines ("Uh, what's" before "Uh, what's your name?") and exact repeats ("Um, alright." twice) no longer appear. Lines are keyed by Grok's `item_id`; a late `updated` after `completed`, or a repeated `completed`, changes nothing.
- **No partial or duplicate relays with Grok**: the relay keys turns by the same `item_id`, so the session gets one message per utterance with the final text. A repeated transcript for an utterance that was already sent is never sent again.
- **Provider choice is saved**: picking Gemini or Grok on the Talk tab now saves it as the default provider, so the Settings tab and the Talk chip use the same value after you leave and come back. The key-less test tone stays a one-off choice and is labelled "not saved". The Talk tab keeps its provider select when the chosen provider has no key, so you can switch back.

### Documentation

- **Demo video in the README**: a 35-second promo (`docs/media/voice-mode-promo.mp4`, 3.2 MB) with a poster image linking to it. Session shots are privacy-edited captures of the real KiroCrew UI, the title cards are drawn, and the voices are Gemini Live and Grok Voice model voices. It is not a live recording.

## [0.1.2] - 2026-12-06

Problems can be reported on GitHub with a redacted diagnostics bundle the app builds for you, and the logs no longer risk keeping secrets or personal data.

### Diagnostics

- **Bug report bundle**: Settings > Diagnostics has Copy diagnostics for a bug report, Download .txt, Show log location and a Report a bug link. The bundle holds the app version and build, KiroCrew version, OS, provider, non-secret settings, whether each key is set, and the last 300 log lines plus notable lines, all redacted. It is served by a new owner-only route, `GET /api/diagnostics`.
- **Log redaction**: every line in `data/logs/backend.log` passes a central redaction filter: the formatter, Python warnings and raw stderr. The filter removes saved API key values, key and token shapes, Authorization and cookie values, tickets and nonces, e-mail addresses, non-loopback IPs and user names in home paths. Error classes, status codes, close codes, timings, state changes and build ids stay.

### GitHub

- **Issue templates**: bug report and feature request forms. The bug form asks for the versions, provider, OS, steps, expected and actual behaviour, and the bundle, with a warning not to paste keys. Blank issues stay allowed.

### Store listing

- **Discover metadata**: the app description starts with a one-sentence summary, and the listing has tags, highlights, real Talk screenshots and a 1200x675 hero image in light and dark.
- The README credits Kiro (kiro.dev).

### Other

- The app is now called **Voice Mode** (it was "Voice Mode (spike)") in the dashboard and on its page.
- README has a short Troubleshooting & logs section.
- **CI**: the offline suite runs on Ubuntu and macOS together with readiness tests, ruff and actionlint. CodeQL and Dependabot are enabled, and GitHub Actions are pinned by commit SHA. A `v*` tag runs the same checks before `release.yml` creates the GitHub release.
- The git history was rewritten once to use a single author identity, so commit SHAs differ from earlier clones.

## [0.1.1] - 2026-12-06

Settings pick languages and audio devices by name, and the voice list follows the provider you chose.

### Settings

- **Languages by name**: the default language is a single select and Other languages I speak is a multi-select. Both show names from `Intl.DisplayNames` with no codes, and list only the languages the selected provider documents as live.
- **Real output devices**: the output device picker lists the browser's audio outputs plus System default and applies the choice with `setSinkId`. Device names need a microphone grant, requested once by the Show device names button.
- **Voice per provider**: Voice is one select per provider, filled from that provider's documented voice list with a Provider default option. Each provider keeps its own stored choice and the backend validates it against the list.

### Documentation

The README follows the repository rename to `kirocrew-voice-mode-app`, shows real Talk button screenshots and a Settings layout sketch that matches this version.

## [0.1.0] - 2026-12-06

First public version. Talk starts with a sound cue and a short spoken welcome, the Settings page uses the KiroCrew theme, and failures say what went wrong.

### Talk

- **Spoken welcome**: a fresh start plays a short cue, then one fixed sentence in the current language asking what you want to do. The welcome is skipped when you speak first, is never sent to the session as a prompt and is not repeated on a socket reconnect. The Settings toggles Sound cues and Spoken greeting both default on.
- **Talk chip refresh**: the app asks KiroCrew to re-read the Talk chip status through the host's close refresh. A guard keeps an older loaded voice store from blocking Talk start.

### Settings

- **Host theme**: Settings reuses the KiroCrew theme tokens and groups its options into Provider and keys, Languages, Audio, Behavior, Usage per model (estimate) and Diagnostics. Key fields are masked with show/hide and saved/not-set badges.

### Diagnostics

- **Build stamp**: the UI carries a version, build id and content hash, and sibling imports use `?v=<build>` so a stale module cannot stay cached. `tools/stamp_build.py` writes the stamp.
- **Backend log**: lifecycle lines and client diagnostics go to `data/logs/backend.log` with a timestamp, app version and build id on each line, and without secrets or transcripts.

### Fixes

- The page socket claim is serialized so only one conversation opens, and the microphone and socket are released when a start is refused.
- Owner speech counts as activity for the idle watchdog.
- A broker lookup that misses refreshes the session list. Malformed nonces are rejected and the approval warning refreshes.
- Slot lookups read alternate slot-key aliases.
- The Grok event stream stays alive on non-string tool arguments.
- Settings rejects non-string enum values with an error instead of a 500.

### Documentation

A public README with illustrations, and an MIT `LICENSE`.

## [0.0.1] - 2026-12-04

Spike. Everything before the first numbered release.

### Voice

- **Providers**: Gemini and Grok realtime adapters behind one backend, with a broker that reads and steers KiroCrew sessions.
- **Relay mode**: your transcript becomes the session prompt verbatim. The voice model only speaks short summaries, announces results, pending approvals and errors, and never answers an approval. A background send keeps the spoken acknowledgement instant.
- **Talk chip**: Talk starts voice in place for the current session, toggles without a popover and shows its state. It sends the bare slot key and reads the session through the session list.
- **Transcription hints**: Gemini input language hints are en-US plus the `transcriptionLanguages` setting, default pl-PL.
- **Usage**: per-provider token and minute counters with a dated price table and an estimate in Settings.

### Fixes

- A newer page socket replaces a lingering one, and starting voice while another conversation runs reports an error.
- Errors include the HTTP status and the gateway code token.
- `statusPath` in the manifest is relative to `/apps/<app>/api/`, and the app has a store icon.
