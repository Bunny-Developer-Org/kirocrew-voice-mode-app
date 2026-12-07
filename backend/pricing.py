"""Dated price table for the local usage ESTIMATE. Not a bill.

Prices fetched 2026-12-04:
  * gemini-4-live, Paid Tier, per 1M tokens: https://aistudio.google.com/docs/models/gemini-4-live#pricing
    input TEXT 0.75, AUDIO 3.00, IMAGE/VIDEO 1.00; output TEXT 4.50 (thinking billed as text output), AUDIO 12.00.
    No cached-input price is listed, so cached tokens are "price unknown".
  * grok-voice-3.0 speech-to-speech: $0.08 per minute: https://docs.grok.com/developers/models ("Voice Pricing").
    The "$0.004 / text input" line has no stated unit and is left out.
  * gpt-realtime-2.1, per 1M tokens (fetched 2026-12-07): https://developers.openai.com/api/docs/pricing.md
    audio in 32.00 / cached 0.40 / out 64.00; text in 4.00 / cached 0.40 / out 24.00; image in 5.00 / cached 0.50.

  * claude-haiku-5-5 (OpenAI prompt cleanup, fetched 2026-12-07): $0.10 in / $0.50 out per 1M tokens for prompts up to
    100,000 tokens (https://platform.claude.com/docs/en/about-claude/pricing).

Rule: an unknown model, modality or counter is reported as "price unknown"; no number is guessed for it.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

PRICES_CHECKED = "2026-12-04"
STALE_AFTER_DAYS = 60
SOURCES = {
    "gemini": "https://aistudio.google.com/docs/models/gemini-4-live#pricing",
    "grok": "https://docs.grok.com/developers/models",
    "openai": "https://developers.openai.com/api/docs/pricing",
    "anthropic": "https://platform.claude.com/docs/en/about-claude/pricing",
}
VENDOR_USAGE_PAGES = {
    "gemini": "https://aistudio.google.com/usage",
    "grok": "https://console.x.ai",
    "openai": "https://platform.openai.com/usage",
    "anthropic": "https://platform.claude.com/usage",
}
ESTIMATE_TOOLTIP = (
    "Estimate computed locally from vendor-reported tokens (Gemini, OpenAI) or connection minutes (Grok) and the price "
    f"table dated {PRICES_CHECKED}. Not your vendor bill."
)

MODELS: dict[str, dict[str, Any]] = {
    "gemini/gemini-4-live": {
        "basis": "tokens",
        "input_per_m": {"TEXT": 0.75, "AUDIO": 3.00, "IMAGE": 1.00, "VIDEO": 1.00},
        "output_per_m": {"TEXT": 4.50, "AUDIO": 12.00},
        "source": SOURCES["gemini"],
    },
    "openai/gpt-realtime-2.1": {
        "basis": "tokens",
        "input_per_m": {"TEXT": 4.00, "AUDIO": 32.00, "IMAGE": 5.00},
        "output_per_m": {"TEXT": 24.00, "AUDIO": 64.00},
        "cached_per_m": {"TEXT": 0.40, "AUDIO": 0.40, "IMAGE": 0.50},
        "source": SOURCES["openai"],
    },
    "grok/grok-voice-3.0": {
        "basis": "minutes",
        "per_minute": 0.08,
        "source": SOURCES["grok"],
    },
    # "Improve my prompts" text calls (prices fetched 2026-12-06; thinking is billed as output on Gemini).
    "gemini/gemini-3.5-flash-lite": {
        "basis": "tokens",
        "input_per_m": {"TEXT": 0.30},
        "output_per_m": {"TEXT": 2.50},
        "source": "https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing",
    },
    "anthropic/claude-haiku-5-5": {
        "basis": "tokens",
        "input_per_m": {"TEXT": 0.10},
        "output_per_m": {"TEXT": 0.50},
        "source": SOURCES["anthropic"],
    },
    "grok/grok-4.20-0309-non-reasoning": {
        "basis": "tokens",
        "input_per_m": {"TEXT": 1.25},
        "output_per_m": {"TEXT": 2.50},
        "source": "https://docs.grok.com/developers/models",
    },
}


def stale(today: _dt.date | None = None) -> bool:
    today = today or _dt.date.today()
    return (today - _dt.date.fromisoformat(PRICES_CHECKED)).days > STALE_AFTER_DAYS


def cost(model_key: str, counters: dict[str, Any]) -> dict[str, Any]:
    """{"usd": float|None, "unknown": [what has no price], "basis": str}.

    `usd` sums only priced parts; it is None when nothing could be priced. `unknown` lists every counter with a
    non-zero amount and no price, so the UI can say "price unknown" instead of a guess.
    """
    table = MODELS.get(model_key)
    if table is None:
        used = (counters.get("minutes") or 0) > 0 or any(_nonzero(v) for v in (counters.get("tokens") or {}).values())
        return {"usd": None, "unknown": [f"model {model_key}"] if used else [], "basis": "unknown"}
    if table["basis"] == "minutes":
        minutes = float(counters.get("minutes") or 0.0)
        return {"usd": round(minutes * table["per_minute"], 6), "unknown": [], "basis": "minutes"}
    tokens = counters.get("tokens") or {}
    usd = 0.0
    priced = False
    unknown: list[str] = []
    for direction, rates in (("input", table["input_per_m"]), ("output", table["output_per_m"])):
        for modality, n in (tokens.get(direction) or {}).items():
            if not n:
                continue
            rate = rates.get(modality)
            if rate is None:
                unknown.append(f"{direction} {modality}")
            else:
                usd += n * rate / 1_000_000
                priced = True
    thoughts = tokens.get("thoughts") or 0
    if thoughts:  # billed at the text output rate (Google staff answer, see research; unverified for 4-live)
        usd += thoughts * table["output_per_m"]["TEXT"] / 1_000_000
        priced = True
    cached_rates = table.get("cached_per_m")
    for modality, n in (tokens.get("cached") or {}).items():
        if not n:
            continue
        if cached_rates and modality in cached_rates:
            usd += n * cached_rates[modality] / 1_000_000
            priced = True
        else:
            unknown.append("cached input")
            break
    return {"usd": round(usd, 6) if priced else None, "unknown": unknown, "basis": "tokens"}


def _nonzero(v: Any) -> bool:
    if isinstance(v, dict):
        return any(_nonzero(x) for x in v.values())
    return bool(v)
