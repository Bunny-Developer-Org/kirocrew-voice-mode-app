"""Gemini 4 Live adapter (model ``gemini-4-live``).

Protocol sources, fetched 2026-12-04:
  * Live API WebSockets reference, https://aistudio.google.com/api-reference/live
    (endpoint path, BidiGenerateContentSetup fields, serverContent / toolCall /
    toolCallCancellation / goAway / sessionResumptionUpdate, inputTranscription,
    outputTranscription, realtimeInput.audio)
  * Model page, https://aistudio.google.com/docs/models/gemini-4-live
    (fast mode = omit thinking_level; NON_BLOCKING + scheduling; send_context_update)
  * Session management, https://aistudio.google.com/docs/live-api/session-management
    (WebSocket JSON for ``contextUpdate.systemInstruction`` / ``tools``)
  * Tools, https://aistudio.google.com/docs/live-api/tools
    (``behavior``: NON_BLOCKING; ``response.scheduling``: WHEN_IDLE | INTERRUPT | SILENT)
  * Capabilities, https://aistudio.google.com/docs/live-api/capabilities
    (``speechConfig.voiceConfig.prebuiltVoiceConfig.voiceName``, ``speechConfig.languageCode``)

UNVERIFIED (no live call was made; first confirmed at plan step 4):
  * How an API key is presented. The reference documents ephemeral tokens
    (``access_token`` query / ``Authorization: Token``) only. This adapter sends the
    key in the ``x-goog-api-key`` header (the standard Google API header) so it never
    appears in a URL or a log line; the fallback is the ``?key=`` query parameter.
  * Whether lower-case JSON-schema ``type`` values in function parameters are accepted.
  * Audio mime strings ``audio/pcm;rate=16000`` in, ``audio/pcm;rate=24000`` out.
  * Whether the model follows a mid-session ``contextUpdate`` language change (plan step 7).
"""

from __future__ import annotations

import asyncio
import base64
from typing import Any, AsyncIterator

from .base import (
    AudioOut, Closed, Connector, Event, GoAway, Interrupted, Provider, ProviderError,
    Resumable, Socket, ToolCall, ToolCancel, Transcript, TurnComplete, Usage, safe_json,
)

ENDPOINT = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
MODEL = "models/gemini-4-live"
DEFAULT_VOICE = "Kore"


def function_declarations(tools: list[dict[str, Any]], schema_field: str = "parameters") -> list[dict[str, Any]]:
    """``schema_field`` is "parameters" (OpenAPI-style) or "parametersJsonSchema" (plain JSON Schema).

    UNVERIFIED which one gemini-4-live accepts for lower-case types; switch at plan step 4 if setup is refused.
    """
    out = []
    for t in tools:
        decl: dict[str, Any] = {"name": t["name"], "description": t["description"]}
        if t.get("parameters", {}).get("properties"):
            decl[schema_field] = t["parameters"]
        # gemini-4-live runs calls NON_BLOCKING by default [docs: live-api/tools], so BLOCKING is explicit.
        decl["behavior"] = "NON_BLOCKING" if t.get("async") else "BLOCKING"
        out.append(decl)
    return out


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(
        self, *, api_key: str, connector: Connector, instructions_for: "callable",
        tools: list[dict[str, Any]], language: str = "en-US", voice: str = "",
        language_method: str = "context_update", schema_field: str = "parameters",
        transcription_languages: list[str] | None = None,
    ) -> None:
        self._key = api_key
        self._connector = connector
        self._instructions_for = instructions_for  # language -> system instruction text
        self._tools = tools
        self._language = language
        self._voice = voice or DEFAULT_VOICE
        self.language_method = language_method
        self._schema_field = schema_field
        self._extra_langs = list(transcription_languages or [])
        self._ready = False  # True only between setupComplete and the next reconnect
        self._sock: Socket | None = None
        self._it: Any = None
        self._handle = ""
        self._closed = False
        self._swap: asyncio.Future[None] | None = None

    # -- setup ---------------------------------------------------------------
    def _setup(self) -> dict[str, Any]:
        resumption: dict[str, Any] = {"handle": self._handle} if self._handle else {}
        return {
            "setup": {
                "model": MODEL,
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self._voice}},
                        "languageCode": self._language,
                    },
                },
                "systemInstruction": {"parts": [{"text": self._instructions_for(self._language)}]},
                "tools": [{"functionDeclarations": function_declarations(self._tools, self._schema_field)}],
                # languageCodes: "BCP-47 language codes providing hints about the languages present in the audio.
                # If omitted or empty, defaults to automatic language detection." (Live API reference,
                # AudioTranscriptionConfig, fetched 2026-12-04). Without a hint a short English utterance was
                # transcribed as Dutch ("Heiligen"). The current language goes first; the owner's others follow.
                "inputAudioTranscription": {"languageCodes": self._hint_languages()},
                "outputAudioTranscription": {},
                "sessionResumption": resumption,
                "contextWindowCompression": {"slidingWindow": {}},
            }
        }

    def _hint_languages(self) -> list[str]:
        return list(dict.fromkeys([self._language, *self._extra_langs]))[:4]

    async def connect(self) -> None:
        import json

        self._sock = await self._connector(ENDPOINT, {"x-goog-api-key": self._key})
        self._it = self._sock.__aiter__()
        await self._sock.send(json.dumps(self._setup()))
        for _ in range(20):  # setupComplete must arrive before any other client message
            try:
                raw = await asyncio.wait_for(self._it.__anext__(), 15)
            except (StopAsyncIteration, asyncio.TimeoutError):
                break
            msg = safe_json(raw)
            if msg and "setupComplete" in msg:
                self._ready = True
                return
        # Keep the vendor's close code and reason: it is how a refused setup explains itself (no key in it).
        code = getattr(self._sock, "close_code", None)
        reason = getattr(self._sock, "close_reason", None)
        raise ConnectionError("gemini: no setupComplete" + (f" (close {code} {str(reason or '')[:100]})" if code else ""))

    # -- client messages -----------------------------------------------------
    async def _send(self, obj: dict[str, Any]) -> None:
        import json

        if self._sock is None:
            raise ConnectionError("gemini: not connected")
        await self._sock.send(json.dumps(obj))

    async def send_audio(self, pcm: bytes) -> None:
        if not self._ready:
            return  # nothing may precede setupComplete (setup / reconnect window)
        await self._send({"realtimeInput": {"audio": {
            "data": base64.b64encode(pcm).decode("ascii"), "mimeType": "audio/pcm;rate=16000"}}})

    async def send_tool_result(
        self, call_id: str, name: str, result: dict[str, Any], *, scheduling: str | None = None
    ) -> None:
        response: dict[str, Any] = {"result": result}
        if scheduling:
            response["scheduling"] = scheduling
        await self._send({"toolResponse": {"functionResponses": [
            {"id": call_id, "name": name, "response": response}]}})

    async def send_event(self, text: str) -> None:
        """A session event as realtime TEXT input. The Live reference says realtime text "can be sent continuously
        without interruption to model generation" (BidiGenerateContentRealtimeInput.text), unlike clientContent, which
        interrupts. UNVERIFIED: that gemini-4-live answers it by voice; the fallback is clientContent with turnComplete."""
        if not self._ready:
            return
        await self._send({"realtimeInput": {"text": text}})

    async def update_language(self, bcp47: str) -> str:
        self._language = bcp47
        if self.language_method == "reconnect":
            await self.reconnect()
            return "reconnect"
        await self._send({"contextUpdate": {"systemInstruction": {
            "parts": [{"text": self._instructions_for(bcp47)}]}}})
        return "context_update"

    async def reconnect(self) -> None:
        """Swap to a new socket with the stored resumption handle (GoAway, language)."""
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

    # -- server messages -----------------------------------------------------
    def _parse(self, raw: str | bytes) -> list[Event]:
        msg = safe_json(raw)
        if msg is None:
            return []
        out: list[Event] = []
        um = msg.get("usageMetadata")
        if isinstance(um, dict):
            # Before serverContent: when both arrive together, the usage belongs to the turn that completes here.
            out.append(Usage(um))
        sc = msg.get("serverContent")
        if isinstance(sc, dict):
            turn = sc.get("modelTurn")
            if isinstance(turn, dict):
                for part in turn.get("parts") or []:
                    blob = part.get("inlineData") if isinstance(part, dict) else None
                    if isinstance(blob, dict) and isinstance(blob.get("data"), str):
                        try:
                            out.append(AudioOut(base64.b64decode(blob["data"])))
                        except ValueError:
                            out.append(ProviderError("bad audio chunk"))
            for key, role in (("inputTranscription", "user"), ("outputTranscription", "assistant")):
                tr = sc.get(key)
                if isinstance(tr, dict) and isinstance(tr.get("text"), str) and tr["text"]:
                    out.append(Transcript(role, tr["text"]))
            if sc.get("interrupted") is True:
                out.append(Interrupted())
            if sc.get("turnComplete") is True:
                out.append(TurnComplete())
        tc = msg.get("toolCall")
        if isinstance(tc, dict):
            for fc in tc.get("functionCalls") or []:
                if isinstance(fc, dict) and isinstance(fc.get("name"), str):
                    args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                    out.append(ToolCall(str(fc.get("id", "")), fc["name"], args))
        tcc = msg.get("toolCallCancellation")
        if isinstance(tcc, dict) and isinstance(tcc.get("ids"), list):
            out.append(ToolCancel([str(i) for i in tcc["ids"]]))
        ga = msg.get("goAway")
        if isinstance(ga, dict):
            out.append(GoAway(str(ga.get("timeLeft", ""))))
        sru = msg.get("sessionResumptionUpdate")
        if isinstance(sru, dict) and sru.get("resumable") is True and sru.get("newHandle"):
            self._handle = str(sru["newHandle"])
            out.append(Resumable(self._handle))
        return out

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
            except Exception as exc:  # connection errors end the stream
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
