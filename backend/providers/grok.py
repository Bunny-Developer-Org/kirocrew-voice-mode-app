"""Grok Voice adapter (``grok-voice-3.0``).

Protocol sources, fetched 2026-12-04 from
https://docs.grok.com/developers/model-capabilities/audio/voice-agent
(a.k.a. "Speech to Speech"):
  * endpoint ``wss://api.x.ai/v1/realtime?model=<id>``, ``Authorization: Bearer`` header,
    server side only (browsers need ephemeral tokens)
  * ``session.update`` with ``instructions``, ``voice``, ``turn_detection.type = server_vad``,
    ``tools`` of type ``function``, ``reasoning.effort``, ``resumption.enabled``,
    ``audio.input|output.format {type, rate}`` and ``transport = "binary"``
  * binary transport: raw PCM16 LE frames both ways, lifecycle events stay JSON
  * ``response.function_call_arguments.done`` -> ``conversation.item.create`` with a
    ``function_call_output`` -> ``response.create`` only after ALL outputs of a parallel
    batch are sent, and after playback drained (docs "Avoid audio overlap during tool calls")
  * ``conversation.created.conversation.id`` + ``?conversation_id=`` for resumption
  * ``audio.input.transcription.language_hint`` can change mid-session; ``es`` and ``pt``
    need regional variants; unknown codes are ignored; Polish is NOT in the supported list

UNVERIFIED (no live call; settled at plan steps 4 and 7):
  * ``input_audio_buffer.speech_started`` (barge-in), ``response.output_audio_transcript.delta``
    and ``conversation.item.input_audio_transcription.completed`` are OpenAI-realtime names
    the docs say Grok follows; the docs page lists only the differences.
  * Whether truncating the interrupted item is needed (no truncate call is sent).
  * Whether ``reasoning.effort = "none"`` hurts tool use.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from .base import (
    AudioOut, Closed, Connector, Event, Interrupted, Provider, ProviderError, Resumable,
    Socket, ToolCall, Transcript, TurnComplete, Usage, safe_json,
)

ENDPOINT = "wss://api.x.ai/v1/realtime"
MODEL = "grok-voice-3.0"
DEFAULT_VOICE = "eve"
# Language hints the docs list (BCP-47). Anything else is steered through instructions only.
HINT_LANGS = {
    "en", "ar-EG", "ar-SA", "ar-AE", "bn", "zh", "fr", "de", "hi", "id", "it", "ja", "ko",
    "pt-BR", "pt-PT", "ru", "es-MX", "es-ES", "tr", "vi",
}


def function_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "name": t["name"], "description": t["description"],
         "parameters": t.get("parameters") or {"type": "object", "properties": {}}}
        for t in tools
    ]


class GrokProvider(Provider):
    name = "grok"

    def __init__(
        self, *, api_key: str, connector: Connector, instructions_for: "callable",
        tools: list[dict[str, Any]], language: str = "en-US", voice: str = "",
        reasoning_effort: str = "none",
    ) -> None:
        self._key = api_key
        self._connector = connector
        self._instructions_for = instructions_for
        self._tools = tools
        self._language = language
        self._voice = voice or DEFAULT_VOICE
        self._effort = reasoning_effort
        self._sock: Socket | None = None
        self._it: Any = None
        self._conversation_id = ""
        self._closed = False
        self._swap: asyncio.Future[None] | None = None
        self._outstanding: set[str] = set()
        self._want_continue = False
        self._ready = False

    def _audio(self, language_hint: str = "") -> dict[str, Any]:
        # S11: user transcript events need a transcription model [docs, OpenAI-compat section].
        transcription: dict[str, Any] = {"model": "grok-transcribe"}
        if language_hint:
            transcription["language_hint"] = language_hint
        return {
            "input": {"format": {"type": "audio/pcm", "rate": 16000}, "transport": "binary", "transcription": transcription},
            "output": {"format": {"type": "audio/pcm", "rate": 24000}, "transport": "binary"},
        }

    def _session(self) -> dict[str, Any]:
        return {
            "type": "session.update",
            "session": {
                "instructions": self._instructions_for(self._language),
                "voice": self._voice,
                "turn_detection": {"type": "server_vad"},
                "tools": function_tools(self._tools),
                "reasoning": {"effort": self._effort},
                "resumption": {"enabled": True},
                "audio": self._audio(),
            },
        }

    async def connect(self) -> None:
        url = f"{ENDPOINT}?model={MODEL}"
        if self._conversation_id:
            url += f"&conversation_id={self._conversation_id}"
        self._ready = False
        self._sock = await self._connector(url, {"Authorization": f"Bearer {self._key}"})
        self._it = self._sock.__aiter__()
        await self._sock.send(json.dumps(self._session()))
        # shortcut: ready as soon as session.update is sent; waiting for `session.updated` is not
        # done because that event name is unverified. Frames sent in between are queued by the server.
        self._ready = True

    async def _send(self, obj: dict[str, Any]) -> None:
        if self._sock is None:
            raise ConnectionError("grok: not connected")
        await self._sock.send(json.dumps(obj))

    async def send_audio(self, pcm: bytes) -> None:
        if not self._ready or self._sock is None:
            return
        if self._sock is None:
            raise ConnectionError("grok: not connected")
        await self._sock.send(pcm)  # binary transport: raw PCM16 LE, no header

    async def send_tool_result(
        self, call_id: str, name: str, result: dict[str, Any], *, scheduling: str | None = None
    ) -> None:
        await self._send({"type": "conversation.item.create", "item": {
            "type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}})
        self._outstanding.discard(call_id)
        if not self._outstanding:
            self._want_continue = True  # response.create waits for playback_idle()

    async def send_event(self, text: str) -> None:
        """A session event as a user message item; `response.create` follows once playback has drained (docs: avoid
        overlapping audio). UNVERIFIED which role the realtime API prefers for app-side notices."""
        if not self._ready:
            return
        await self._send({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
        if not self._outstanding:
            self._want_continue = True

    async def playback_idle(self) -> None:
        if self._want_continue and not self._outstanding:
            self._want_continue = False
            await self._send({"type": "response.create"})

    async def update_language(self, bcp47: str) -> str:
        self._language = bcp47
        session: dict[str, Any] = {"instructions": self._instructions_for(bcp47)}
        base = bcp47.split("-")[0]
        hint = bcp47 if bcp47 in HINT_LANGS else (base if base in HINT_LANGS else "")
        method = "instructions"
        if hint:
            # Resend the WHOLE audio block: if the server replaces `audio` shallowly, a partial
            # object would reset format and transport [unverified, needs a live gate].
            session["audio"] = self._audio(hint)
            method = "hint+instructions"
        await self._send({"type": "session.update", "session": session})
        return method

    async def reconnect(self) -> None:
        loop = asyncio.get_running_loop()
        self._swap = loop.create_future()
        old = self._sock
        self._ready = False
        try:
            self._sock = None
            if old is not None:
                await old.close()
            await self.connect()
        finally:
            fut, self._swap = self._swap, None
            if fut is not None and not fut.done():
                fut.set_result(None)

    def _parse(self, raw: str | bytes) -> list[Event]:
        if isinstance(raw, (bytes, bytearray)):
            return [AudioOut(bytes(raw))]
        msg = safe_json(raw)
        if msg is None:
            return []
        t = msg.get("type")
        if t == "conversation.created":
            conv = msg.get("conversation")
            if isinstance(conv, dict) and isinstance(conv.get("id"), str):
                self._conversation_id = conv["id"]
                return [Resumable(self._conversation_id)]
        elif t == "input_audio_buffer.speech_started":
            return [Interrupted()]
        elif t in ("response.output_audio_transcript.delta", "response.audio_transcript.delta"):
            if isinstance(msg.get("delta"), str) and msg["delta"]:
                return [Transcript("assistant", msg["delta"])]
        elif t in ("conversation.item.input_audio_transcription.completed",
                   "conversation.item.input_audio_transcription.updated"):
            # Both events carry `item_id` and the WHOLE transcript so far (`updated` is cumulative, may correct earlier
            # text, and can arrive after `completed`; `completed` can repeat). Keyed by item id downstream, so one
            # utterance is one line and one turn. https://docs.grok.com/developers/rest-api-reference/inference/voice
            text = msg.get("transcript")
            item = msg.get("item_id") if isinstance(msg.get("item_id"), str) else ""
            if isinstance(text, str) and text:
                return [Transcript("user", text, final=t.endswith("completed"), cumulative=True, item_id=item[:80])]
        elif t == "response.function_call_arguments.done":
            raw_args = msg.get("arguments")
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args or "{}")
                except ValueError:
                    args = {}
            else:
                # A non-string arguments field must not raise TypeError and kill the event stream.
                args = raw_args if isinstance(raw_args, dict) else {}
            call_id = str(msg.get("call_id", ""))
            self._outstanding.add(call_id)
            return [ToolCall(call_id, str(msg.get("name", "")), args if isinstance(args, dict) else {})]
        elif t == "response.done":
            # Billing is per minute (our clock). A `usage` object is not documented for the realtime API; if one is
            # sent, keep its numbers unpriced (path unverified: response.done.response.usage).
            resp = msg.get("response")
            usage = resp.get("usage") if isinstance(resp, dict) else None
            return ([Usage(usage)] if isinstance(usage, dict) else []) + [TurnComplete()]
        elif t == "error":
            err = msg.get("error")
            detail = err.get("message") if isinstance(err, dict) else None
            return [ProviderError(str(detail or "provider error")[:200])]
        return []

    async def events(self) -> AsyncIterator[Event]:
        while not self._closed:
            it = self._it
            try:
                while True:
                    raw = await it.__anext__()
                    for ev in self._parse(raw):
                        yield ev
            except StopAsyncIteration:
                pass
            except Exception as exc:
                if not self._closed and self._swap is None and self._it is it:
                    yield ProviderError(f"connection error: {type(exc).__name__}")
            if self._swap is not None:
                await asyncio.shield(self._swap)
            if self._it is not it and not self._closed:
                continue
            break
        yield Closed()

    async def close(self) -> None:
        self._closed = True
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                await sock.close()
            except Exception:
                pass
