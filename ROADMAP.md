# Roadmap

What is planned for Voice Mode, in suggested order. Each item has a GitHub issue with a "Done when" checklist. Nothing here is a promise of a date.

## Quality

| Item | Issue | Status |
| --- | --- | --- |
| Live-test gaps: Polish recognition, speakers (echo handling), Grok after the latest changes, output-device switching | [#3](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/3) | planned |
| Usage cost accuracy: settle Gemini `usageMetadata` semantics from a live session, show prompt-cleanup calls | [#4](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/4) | planned |
| Settings page UI review: light and dark theme, narrow widths | [#5](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/5) | planned |

## Providers

| Item | Issue | Status |
| --- | --- | --- |
| A third realtime provider: OpenAI Realtime first (same event family as the Grok adapter, one key), Deepgram Voice Agent second, Amazon Nova Sonic avoided for now (SigV4, HTTP/2, SDK, no Polish) | [#6](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/6) | OpenAI Realtime built, offline tests only, not yet live-tested; its prompt cleanup uses Anthropic `claude-haiku-5-5` with a separate Anthropic key (replaces the deprecated `gpt-4o-mini`; also untested live); Deepgram next |

## Reach

| Item | Issue | Status |
| --- | --- | --- |
| Linux (Ubuntu): declared in `app.json`; offline and browser UI tests pass on Ubuntu 24.04 in a container | [#7](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/7) | declared, desktop test pending (microphone, audio, output picker, KiroCrew Linux webview) |
| Windows: not declared; the key store needs its own design | [#7](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/7) | not started |
| Host request: a placement option so Talk can sit next to the composer mic | [#8](https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/8) | planned |

## Releases

Fixes between releases do not bump the version. Each one adds an entry under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md). A release turns that section into `## [X.Y.Z] - date`, raises `version` in `app.json` and is tagged `vX.Y.Z`. See [RELEASING.md](RELEASING.md).
