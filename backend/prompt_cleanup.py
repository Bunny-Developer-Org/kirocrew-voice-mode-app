"""'Improve my prompts': one stateless text-model call that turns the owner's spoken words into a clear prompt.

Security property kept: the voice model (which reads session content) still never authors a prompt. This call is a
SEPARATE request to a small text model with the same provider's key. Its only input is the owner's own final
transcript for one utterance plus a language hint: no session text, no voice-model output, no history. Any failure,
timeout or odd output falls back to the verbatim transcript.

Models (checked 2026-12-06):
  * Gemini: `gemini-3.5-flash-lite`, "Our fastest, most cost-effective 3.5 model for high-throughput execution"
    (https://aistudio.google.com/docs/models), generateContent REST
    (https://aistudio.google.com/api-reference/generate-content). Paid tier $0.30 / 1M input, $2.50 / 1M output
    including thinking (https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing).
  * Grok: `grok-4.20-0309-non-reasoning`, the cheapest listed text model, non-reasoning for latency,
    $1.25 / 1M input, $2.50 / 1M output (https://docs.grok.com/developers/models), chat completions
    (https://docs.grok.com/developers/rest-api-reference/inference/chat).
  * OpenAI provider: Anthropic `claude-haiku-5-5` (owner decision 2026-12-07, replacing the deprecated gpt-4o-mini).
    The docs spell the API id with dashes; a dotted `claude-haiku-5.5` is not listed. "Fastest" model for
    "high-volume, latency-sensitive tasks such as classification, extraction", $0.10 / 1M input, $0.50 / 1M output
    (https://platform.claude.com/docs/en/models/haiku-5-5/overview, pricing page, read 2026-12-07). Messages API:
    POST https://api.anthropic.com/v1/messages with x-api-key, anthropic-version and max_tokens
    (https://platform.claude.com/docs/en/api/messages). It needs the owner's separate Anthropic key; the OpenAI key
    is never sent to Anthropic. API inputs and outputs are not used for training by default
    (https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training). Its thinking is adaptive;
    how much that adds to latency inside the 2.5 s timeout is unverified.
None has been called live from here; request and response shapes follow the docs and are unverified until the
owner's first live run (the log line says rewritten=yes/no and the fallback reason class).
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .relay import clean_transcript

GEMINI_MODEL = "gemini-3.5-flash-lite"
GROK_MODEL = "grok-4.20-0309-non-reasoning"
HAIKU_MODEL = "claude-haiku-5-5"  # the OpenAI provider's cleanup model; a call to Anthropic with the Anthropic key
# Provider -> (usage/price key prefix, model). The OpenAI voice provider's cleanup is billed by Anthropic.
MODELS = {"gemini": GEMINI_MODEL, "grok": GROK_MODEL, "openai": HAIKU_MODEL}
USAGE_VENDOR = {"gemini": "gemini", "grok": "grok", "openai": "anthropic"}
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROK_URL = "https://api.x.ai/v1/chat/completions"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"  # the value in the Messages API docs example (2026-12-07)
TIMEOUT_SECONDS = 2.5
MAX_GROWTH = 4  # output longer than 4x the transcript is not a rewrite
MAX_OUTPUT_TOKENS = 512

SYSTEM = (
    "You rewrite a person's spoken words, transcribed by speech recognition, into a clear and concise prompt for an AI "
    "coding assistant. Write it in the same language the person spoke. Keep every request, question, constraint, "
    "name, file name, path, number and code identifier. Remove fillers, false starts, greetings and small talk. Fix an "
    "obvious mis-transcription only when you are certain what was meant. Never add a new request, never answer the "
    "question, never explain. Output only the prompt text, with no quotes and no preamble."
)

# http(method, url, headers, json, timeout) -> (status, parsed json or None)
Http = Callable[[str, str, dict[str, str], Any, float], Awaitable[tuple[int, Any]]]


@dataclass
class Result:
    text: str                  # what is sent to the session
    rewritten: bool            # True when `text` came from the cleanup model
    reason: str = ""           # fallback reason class when not rewritten (never the text itself)
    latency_ms: int = 0
    usage_key: str = ""        # provider/model for usage.json, "" when no call was made
    counters: dict[str, Any] = field(default_factory=dict)


async def aiohttp_http(method: str, url: str, headers: dict[str, str], json: Any, timeout: float) -> tuple[int, Any]:
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
        async with s.request(method, url, headers=headers, json=json) as r:
            try:
                return r.status, await r.json(content_type=None)
            except Exception:
                return r.status, None


def _user_message(text: str, language: str) -> str:
    return f"Language hint: {language}\nSpoken words:\n{text}"


def _request(provider: str, key: str, text: str, language: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    if provider == "gemini":
        return (GEMINI_URL.format(model=GEMINI_MODEL), {"x-goog-api-key": key, "Content-Type": "application/json"}, {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": _user_message(text, language)}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": MAX_OUTPUT_TOKENS},
        })
    if provider == "openai":
        return (ANTHROPIC_URL, {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION,
                                "Content-Type": "application/json"}, {
            "model": HAIKU_MODEL,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "system": SYSTEM,
            "messages": [{"role": "user", "content": _user_message(text, language)}],
        })
    return (GROK_URL, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, {
        "model": GROK_MODEL,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _user_message(text, language)}],
        "temperature": 0,
        "max_tokens": MAX_OUTPUT_TOKENS,
    })


def _parse(provider: str, data: Any) -> tuple[str | None, dict[str, Any]]:
    if not isinstance(data, dict):
        return None, {}
    if provider == "gemini":
        from .usage import gemini_counters

        counters = gemini_counters(data["usageMetadata"]) if isinstance(data.get("usageMetadata"), dict) else {}
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        except (KeyError, IndexError, TypeError):
            return None, counters
        return text, counters
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    if provider == "openai":  # Anthropic Messages response
        counters = {"input": {"TEXT": int(usage.get("input_tokens") or 0)},
                    "output": {"TEXT": int(usage.get("output_tokens") or 0)}} if usage else {}
        blocks = data.get("content")
        if not isinstance(blocks, list):
            return None, counters
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        return (text or None), counters
    counters = {"input": {"TEXT": int(usage.get("prompt_tokens") or 0)},
                "output": {"TEXT": int(usage.get("completion_tokens") or 0)}} if usage else {}
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None, counters
    return (text if isinstance(text, str) else None), counters


_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n?(.*?)\n?```$", re.S)


def clean_output(out: str) -> str:
    s = out.strip()
    m = _FENCE.match(s)
    if m:
        s = m.group(1).strip()
    for q in ('"', "'", "\u201c\u201d", "\u2018\u2019", "`"):
        a, b = (q[0], q[-1])
        if len(s) >= 2 and s[0] == a and s[-1] == b:
            s = s[1:-1].strip()
    if s.lower().startswith("prompt:"):
        s = s[7:].strip()
    return clean_transcript(s)


async def improve(provider: str, key: str | None, text: str, language: str, *, http: Http = aiohttp_http,
                  timeout: float | None = None, clock: Callable[[], float] = time.monotonic) -> Result:
    """Rewrite `text` (the owner's own words) or return it unchanged with the fallback reason class."""
    timeout = TIMEOUT_SECONDS if timeout is None else timeout
    if provider not in MODELS:
        return Result(text, False, "provider")
    if not key:
        return Result(text, False, "no_anthropic_key" if provider == "openai" else "no_key")
    url, headers, body = _request(provider, key, text, language)
    usage_key = f"{USAGE_VENDOR[provider]}/{MODELS[provider]}"
    t0 = clock()
    try:
        status, data = await asyncio.wait_for(http("POST", url, headers, body, timeout), timeout)
    except asyncio.TimeoutError:
        return Result(text, False, "timeout", int((clock() - t0) * 1000))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        return Result(text, False, f"error:{type(exc).__name__}"[:40], int((clock() - t0) * 1000))
    ms = int((clock() - t0) * 1000)
    out, counters = _parse(provider, data)
    if status != 200:
        return Result(text, False, f"http_{status}", ms, usage_key if counters else "", counters)
    if out is None:
        return Result(text, False, "bad_response", ms, usage_key if counters else "", counters)
    cleaned = clean_output(out)
    if not cleaned:
        return Result(text, False, "empty", ms, usage_key, counters)
    if len(cleaned) > MAX_GROWTH * max(len(text), 1):
        return Result(text, False, "too_long", ms, usage_key, counters)
    return Result(cleaned, True, "", ms, usage_key, counters)
