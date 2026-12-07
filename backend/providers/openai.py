"""OpenAI Realtime adapter (``gpt-realtime-2.1``), GA WebSocket interface.

Protocol sources, fetched 2026-12-07 from developers.openai.com (markdown versions of the pages):
  * https://developers.openai.com/api/docs/guides/voice-websockets.md   endpoint ``wss://api.openai.com/v1/realtime?model=``,
    ``Authorization: Bearer`` header (server side only)
  * https://developers.openai.com/api/reference/resources/realtime/client-events.md   ``session.update`` schema:
    ``session.type = "realtime"``, ``instructions``, ``tools`` (type function), ``tool_choice``, ``reasoning.effort``,
    ``output_modalities``, ``audio.input.{format, transcription, turn_detection}``, ``audio.output.{format, voice}``.
    Input PCM: "Only a 24kHz sample rate is supported" -> this adapter resamples the page's 16 kHz to 24 kHz.
    Input transcription models listed: whisper-1, gpt-transcribe, gpt-live-transcribe, gpt-4o-transcribe, ... with
    ``language`` (one ISO-639-1 code) or ``languages`` (list; gpt-transcribe and gpt-live-transcribe only).
  * https://developers.openai.com/api/reference/resources/realtime/server-events.md   ``error`` {type, code, message,
    param}, ``response.output_audio.delta`` (base64), ``response.output_audio_transcript.delta``,
    ``conversation.item.input_audio_transcription.delta|completed|failed``, ``input_audio_buffer.speech_started|stopped``,
    ``response.function_call_arguments.done`` ("Also emitted when a Response is interrupted, incomplete, or cancelled"),
    ``response.done`` with ``response.usage`` and ``response.status``
  * https://developers.openai.com/api/docs/guides/realtime-conversations.md   tools flow (function_call_output then
    ``response.create``), interruption on WebSocket (client stops playback; VAD cancels the response)
  * https://developers.openai.com/api/docs/guides/realtime-transcription.md   ``gpt-live-transcribe`` uses ``languages``,
    never both ``language`` and ``languages``; unsupported codes are rejected
  * https://developers.openai.com/api/docs/deprecations.md   whisper-1, gpt-4o-transcribe and gpt-4o-mini-transcribe
    are deprecated (shutdown 2027-02-26) in favour of gpt-live-transcribe / gpt-transcribe

UNVERIFIED (no live call, no key; settled by the owner's first live run):
  * that ``gpt-live-transcribe`` works inside a speech-to-speech session with server VAD (the docs show it in
    transcription sessions; it is listed as a valid ``audio.input.transcription.model`` of a realtime session);
  * Polish for speech and for transcription (no page lists supported languages); a rejected ``languages`` value is
    handled by one retry without the hint, see ``_handle_error``;
  * whether the ``input_audio_transcription.delta`` text is incremental (assumed) or cumulative;
  * the error code ``conversation_already_has_active_response`` (known from the beta API, not on a page read);
  * whether ``response.done.response.usage`` is per response (assumed) and how reasoning tokens are reported;
  * the maximum session length and any resume option (none documented on the pages read; this adapter has no resume,
    ``reconnect()`` opens a fresh session and the model loses the conversation).

Shortcut: ``conversation.item.truncate`` is not sent on interruption. The page does not report how many milliseconds
were played, and an ``audio_end_ms`` beyond the real length is an error. The model therefore believes it said its
whole answer. Upgrade when the page reports played milliseconds per item.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import sys
from array import array
from collections import OrderedDict
from typing import Any, AsyncIterator

from .base import (
    AudioOut, Closed, Connector, Event, Interrupted, Provider, ProviderError,
    Socket, ToolCall, Transcript, TurnComplete, Usage, safe_json,
)

log = logging.getLogger("voice-mode")

ENDPOINT = "wss://api.openai.com/v1/realtime"
MODEL = "gpt-realtime-2.1"
DEFAULT_VOICE = "marin"  # docs: "We recommend marin and cedar for best quality"
TRANSCRIBE_MODEL = "gpt-live-transcribe"
REASONING_EFFORT = "minimal"  # documented values: minimal, low (default), medium, high, xhigh
SEND_RATE = 24000  # the only PCM input rate the session schema accepts
SEEN_EVENTS = 512
KEEP_ITEMS = 32


def function_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "name": t["name"], "description": t["description"],
         "parameters": t.get("parameters") or {"type": "object", "properties": {}}}
        for t in tools
    ]


def iso_languages(*tags: str) -> list[str]:
    """ISO 639-1 codes for the transcription hint: 'pl-PL' -> 'pl'. Order kept, duplicates dropped, at most 4."""
    out: list[str] = []
    for tag in tags:
        base = str(tag).split("-")[0].lower()
        if len(base) == 2 and base.isalpha() and base not in out:
            out.append(base)
    return out[:4]


class Resampler16to24:
    """Streaming 16 kHz -> 24 kHz PCM16 mono (3:2) by linear interpolation. Keeps state between chunks so a chunk
    boundary produces no click. Output sample n sits at input position 2n/3."""

    def __init__(self) -> None:
        self._buf = array("h")
        self._base = 0  # global input index of _buf[0]
        self._n = 0     # next global output index

    def process(self, pcm: bytes) -> bytes:
        if len(pcm) < 2:
            return b""
        new = array("h")
        new.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
        if sys.byteorder == "big":
            new.byteswap()
        self._buf.extend(new)
        out = array("h")
        buf, base, n = self._buf, self._base, self._n
        while True:
            pos, rem = divmod(2 * n, 3)
            i = pos - base
            if i + 1 >= len(buf):
                break
            a = buf[i]
            out.append(a if rem == 0 else a + ((buf[i + 1] - a) * rem) // 3)
            n += 1
        keep = (2 * n) // 3 - base
        del buf[:keep]
        self._base, self._n = base + keep, n
        if sys.byteorder == "big":
            out.byteswap()
        return out.tobytes()


def describe_close(exc: BaseException) -> str:
    """Exception class plus the WebSocket close code and a short reason (never headers or keys)."""
    out = type(exc).__name__
    rcvd = getattr(exc, "rcvd", None)
    code = getattr(rcvd, "code", None) if rcvd is not None else getattr(exc, "close_code", None)
    reason = getattr(rcvd, "reason", None) if rcvd is not None else getattr(exc, "close_reason", None)
    if code:
        out += f" {code}"
    if reason:
        out += f" {str(reason)[:80]}"
    return out


class OpenAIProvider(Provider):
    name = "openai"

    def __init__(
        self, *, api_key: str, connector: Connector, instructions_for: "callable",
        tools: list[dict[str, Any]], language: str = "en-US", voice: str = "",
        transcription_languages: list[str] | None = None,
    ) -> None:
        self._key = api_key
        self._connector = connector
        self._instructions_for = instructions_for
        self._tools = tools
        self._language = language
        self._voice = voice or DEFAULT_VOICE
        self._extra_languages = list(transcription_languages or [])
        self._hint = True  # False after the server rejected the language hint once
        self._sock: Socket | None = None
        self._it: Any = None
        self._closed = False
        self._swap: asyncio.Future[None] | None = None
        self._outstanding: set[str] = set()
        self._seen_calls: set[str] = set()
        self._want_continue = False
        self._idle_ok = False
        self._active: str | None = None  # id of the response being generated
        self._dropped: set[str] = set()  # responses the owner interrupted: their late audio is not played
        self._user_speaking = False
        self._ready = False
        self._rs = Resampler16to24()
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._user_text: OrderedDict[str, str] = OrderedDict()
        self._user_done: OrderedDict[str, None] = OrderedDict()
        self._retry_session = False

    # -- session ------------------------------------------------------------------------
    def _transcription(self) -> dict[str, Any]:
        t: dict[str, Any] = {"model": TRANSCRIBE_MODEL}
        langs = iso_languages(self._language, *self._extra_languages) if self._hint else []
        if langs:
            t["languages"] = langs  # gpt-live-transcribe takes `languages`, never `language` together with it
        return t

    def _session(self) -> dict[str, Any]:
        return {
            "type": "session.update",
            "session": {
                "type": "realtime",
                "output_modalities": ["audio"],
                "instructions": self._instructions_for(self._language),
                "tools": function_tools(self._tools),
                "tool_choice": "auto",
                "reasoning": {"effort": REASONING_EFFORT},
                "audio": {
                    "input": {
                        "format": {"type": "audio/pcm", "rate": SEND_RATE},
                        "transcription": self._transcription(),
                        "turn_detection": {"type": "server_vad", "create_response": True, "interrupt_response": True},
                    },
                    "output": {"format": {"type": "audio/pcm", "rate": 24000}, "voice": self._voice},
                },
            },
        }

    async def connect(self) -> None:
        self._ready = False
        self._rs = Resampler16to24()
        self._active, self._user_speaking = None, False
        self._sock = await self._connector(f"{ENDPOINT}?model={MODEL}", {"Authorization": f"Bearer {self._key}"})
        self._it = self._sock.__aiter__()
        await self._sock.send(json.dumps(self._session()))
        # shortcut: ready once session.update is sent; the server applies frames in order, so waiting for
        # `session.updated` would only add latency.
        self._ready = True

    async def _send(self, obj: dict[str, Any]) -> None:
        if self._sock is None:
            raise ConnectionError("openai: not connected")
        await self._sock.send(json.dumps(obj))

    async def send_audio(self, pcm: bytes) -> None:
        if not self._ready or self._sock is None:
            return
        data = self._rs.process(pcm)
        if data:
            await self._sock.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(data).decode()}))

    # -- tools, events, language --------------------------------------------------------
    async def send_tool_result(
        self, call_id: str, name: str, result: dict[str, Any], *, scheduling: str | None = None
    ) -> None:
        await self._send({"type": "conversation.item.create", "item": {
            "type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}})
        self._outstanding.discard(call_id)
        if not self._outstanding:
            self._want_continue = True  # response.create waits for playback_idle() and for the open response to end

    async def send_event(self, text: str) -> None:
        """A session event as a user message item (the whole text is app-authored and fenced). The reply is requested by
        ``playback_idle()`` once nothing is playing and no response is open (OpenAI refuses a second open response)."""
        if not self._ready:
            return
        await self._send({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
        if not self._outstanding:
            self._want_continue = True

    async def playback_idle(self) -> None:
        if self._want_continue:
            self._idle_ok = True
            await self._maybe_create()

    async def _maybe_create(self) -> None:
        if (self._want_continue and self._idle_ok and not self._outstanding and self._active is None
                and not self._user_speaking):
            self._want_continue = self._idle_ok = False
            self._active = "pending"  # response.created replaces it; a second create must not overlap
            await self._send({"type": "response.create"})

    async def update_language(self, bcp47: str) -> str:
        self._language = bcp47
        await self._send({"type": "session.update", "session": {
            "type": "realtime", "instructions": self._instructions_for(bcp47),
            "audio": {"input": {"transcription": self._transcription()}}}})
        return "hint+instructions"

    async def reconnect(self) -> None:
        loop = asyncio.get_running_loop()
        self._swap = loop.create_future()
        old = self._sock
        self._ready = False
        try:
            self._sock = None
            if old is not None:
                await old.close()
            self._outstanding.clear()
            self._want_continue = self._idle_ok = False
            await self.connect()
        finally:
            fut, self._swap = self._swap, None
            if fut is not None and not fut.done():
                fut.set_result(None)

    # -- server events ------------------------------------------------------------------
    def _first_time(self, event_id: Any) -> bool:
        if not isinstance(event_id, str) or not event_id:
            return True
        if event_id in self._seen:
            return False
        self._seen[event_id] = None
        while len(self._seen) > SEEN_EVENTS:
            self._seen.popitem(last=False)
        return True

    def _parse(self, raw: str | bytes) -> list[Event]:
        msg = safe_json(raw)
        if msg is None:
            return []
        if not self._first_time(msg.get("event_id")):
            return []  # a replayed event: appending its text twice would double words
        t = msg.get("type")
        if t == "response.created":
            resp = msg.get("response")
            self._active = str(resp.get("id", "")) if isinstance(resp, dict) and resp.get("id") else "open"
        elif t == "input_audio_buffer.speech_started":
            self._user_speaking = True
            if self._active and self._active != "pending":
                self._dropped.add(self._active)  # late audio of the cancelled answer must not play
                if len(self._dropped) > 64:
                    self._dropped.pop()
            return [Interrupted()]
        elif t == "input_audio_buffer.speech_stopped":
            self._user_speaking = False
            # The server now creates the answer to this utterance by itself; a pending response.create would answer twice.
            self._want_continue = self._idle_ok = False
        elif t == "response.output_audio.delta":
            if msg.get("response_id") in self._dropped:
                return []
            b64 = msg.get("delta")
            if isinstance(b64, str) and b64:
                try:
                    return [AudioOut(base64.b64decode(b64))]
                except ValueError:
                    return []
        elif t == "response.output_audio_transcript.delta":
            if isinstance(msg.get("delta"), str) and msg["delta"] and msg.get("response_id") not in self._dropped:
                return [Transcript("assistant", msg["delta"], item_id=str(msg.get("item_id", ""))[:80])]
        elif t == "conversation.item.input_audio_transcription.delta":
            return self._user_delta(msg)
        elif t == "conversation.item.input_audio_transcription.completed":
            item = str(msg.get("item_id", ""))[:80]
            text = msg.get("transcript")
            if isinstance(text, str) and text.strip():
                self._user_done[item] = None
                self._user_text.pop(item, None)
                while len(self._user_done) > KEEP_ITEMS:
                    self._user_done.popitem(last=False)
                return [Transcript("user", text, final=True, cumulative=True, item_id=item)]
        elif t == "conversation.item.input_audio_transcription.failed":
            err = msg.get("error") if isinstance(msg.get("error"), dict) else {}
            if err.get("code") != "audio_unintelligible":
                return [ProviderError(f"input transcription failed: {self._tokens(err)}")]
        elif t == "response.function_call_arguments.done":
            return self._tool_call(msg)
        elif t == "response.done":
            return self._response_done(msg)
        elif t == "error":
            return self._handle_error(msg.get("error") if isinstance(msg.get("error"), dict) else {})
        return []

    def _user_delta(self, msg: dict[str, Any]) -> list[Event]:
        item = str(msg.get("item_id", ""))[:80]
        delta = msg.get("delta")
        if item in self._user_done or not isinstance(delta, str) or not delta:
            return []  # a late delta after `completed` must not reopen the line
        text = self._user_text.get(item, "") + delta
        self._user_text[item] = text
        while len(self._user_text) > KEEP_ITEMS:
            self._user_text.popitem(last=False)
        return [Transcript("user", text, final=False, cumulative=True, item_id=item)]

    def _tool_call(self, msg: dict[str, Any]) -> list[Event]:
        call_id = str(msg.get("call_id", ""))
        if not call_id or call_id in self._seen_calls:
            return []
        raw_args = msg.get("arguments")
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args or "{}")
            except ValueError:
                return []  # the docs say this event also fires for an interrupted response: arguments may be cut off
        else:
            args = raw_args
        if not isinstance(args, dict):
            return []
        self._seen_calls.add(call_id)
        self._outstanding.add(call_id)
        return [ToolCall(call_id, str(msg.get("name", "")), args)]

    def _response_done(self, msg: dict[str, Any]) -> list[Event]:
        resp = msg.get("response") if isinstance(msg.get("response"), dict) else {}
        self._active = None
        out: list[Event] = []
        usage = resp.get("usage")
        if isinstance(usage, dict):
            out.append(Usage(usage))
        if resp.get("status") == "failed":
            details = resp.get("status_details") if isinstance(resp.get("status_details"), dict) else {}
            err = details.get("error") if isinstance(details.get("error"), dict) else {}
            out.append(ProviderError(f"response failed: {self._tokens(err)}"))
        out.append(TurnComplete())
        return out

    @staticmethod
    def _tokens(err: dict[str, Any]) -> str:
        """Error class and code token only: these are short vendor identifiers, never user text."""
        parts = [str(err.get(k))[:60] for k in ("type", "code") if isinstance(err.get(k), str) and err.get(k)]
        return " ".join(parts) or "unknown"

    def _handle_error(self, err: dict[str, Any]) -> list[Event]:
        code, param = str(err.get("code") or ""), str(err.get("param") or "")
        if code == "conversation_already_has_active_response":
            self._want_continue = self._idle_ok = True  # retried when the open response ends
            self._active = "open"
            return []
        if self._hint and ("transcription" in param or "language" in param):
            self._hint = False  # the language hint was refused: one retry without it
            self._retry_session = True
            log.info("openai: session.update refused (code=%s param=%s); retrying without language hints", code[:40], param[:60])
            return []
        message = str(err.get("message") or "")[:150]
        return [ProviderError(f"openai error {self._tokens(err)}: {message}".strip())]

    async def _after(self) -> None:
        """Sends that a parsed event asks for (they need the socket, so they cannot live in _parse)."""
        if self._retry_session:
            self._retry_session = False
            await self._send({"type": "session.update", "session": {
                "type": "realtime", "audio": {"input": {"transcription": self._transcription()}}}})
        await self._maybe_create()

    async def events(self) -> AsyncIterator[Event]:
        while not self._closed:
            it = self._it
            try:
                while True:
                    raw = await it.__anext__()
                    out = self._parse(raw)
                    await self._after()  # before yielding: a consumer that stops reading must not hold back a response.create
                    for ev in out:
                        yield ev
            except StopAsyncIteration:
                pass
            except Exception as exc:
                if not self._closed and self._swap is None and self._it is it:
                    yield ProviderError(f"connection error: {describe_close(exc)}")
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
