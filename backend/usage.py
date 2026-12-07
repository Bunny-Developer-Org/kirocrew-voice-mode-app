"""Raw usage counters per provider/model per local day (data/usage.json, version 2).

File shape:
  {"version": 2, "days": {"2026-12-04": {"gemini/gemini-4-live": {
       "minutes": 8.2, "sessions": 3, "turns": 12,
       "tokens": {"input": {"AUDIO": 13500, "TEXT": 1200}, "output": {"AUDIO": 12300},
                  "cached": {"TEXT": 0}, "thoughts": 0, "unclassified_input": 25, "tool_use_prompt": 0},
       "reported": {...numeric fields a vendor sent that we do not price...}}}}}
A version-1 file (flat {"YYYY-MM-DD": minutes}) migrates to days[date]["legacy"] = {"minutes": m}.
Money is never stored: it is computed at read time from backend/pricing.py, so a new price table re-prices history.
Day boundary: local time, the same as the daily minute cap.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from . import pricing

LEGACY = "legacy"
MODALITIES = frozenset({"TEXT", "AUDIO", "IMAGE", "VIDEO", "DOCUMENT"})


def migrate(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict) and raw.get("version") == 2 and isinstance(raw.get("days"), dict):
        return raw
    days: dict[str, Any] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(k, str) and len(k) == 10 and isinstance(v, (int, float)) and not isinstance(v, bool):
                days[k] = {LEGACY: {"minutes": float(v)}}
    return {"version": 2, "days": days}


def _bucket(data: dict[str, Any], day: str, key: str) -> dict[str, Any]:
    return data["days"].setdefault(day, {}).setdefault(key, {})


def add_minutes(data: dict[str, Any], day: str, key: str, minutes: float) -> None:
    b = _bucket(data, day, key)
    b["minutes"] = round(float(b.get("minutes") or 0.0) + max(0.0, minutes), 4)


def add_session(data: dict[str, Any], day: str, key: str) -> None:
    b = _bucket(data, day, key)
    b["sessions"] = int(b.get("sessions") or 0) + 1


def _add(dst: dict[str, Any], name: str, n: Any) -> None:
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n <= 0:
        return
    dst[name] = dst.get(name, 0) + int(n)


def gemini_counters(meta: dict[str, Any]) -> dict[str, Any]:
    """Billing-relevant counters from one Gemini `usageMetadata` (LiveUsageMetadata).

    Input/output are summed from the per-modality detail arrays, not from the totals (Google staff answer: the
    prompt total can exceed the details by formatting tokens that are not billed separately; thoughts are not in
    the total). The gap is kept as `unclassified_input` for transparency.
    """
    out: dict[str, Any] = {"input": {}, "output": {}, "cached": {}}
    for field, direction in (("promptTokensDetails", "input"), ("responseTokensDetails", "output"),
                             ("cacheTokensDetails", "cached")):
        for item in meta.get(field) or []:
            if isinstance(item, dict):
                modality = str(item.get("modality", "")).upper()
                _add(out[direction], modality if modality in MODALITIES else f"OTHER:{modality[:20]}", item.get("tokenCount"))
    thoughts = meta.get("thoughtsTokenCount")
    if isinstance(thoughts, int) and thoughts > 0:
        out["thoughts"] = thoughts
    prompt = meta.get("promptTokenCount")
    if isinstance(prompt, int):
        gap = prompt - sum(out["input"].values())
        if gap > 0:
            out["unclassified_input"] = gap
    tool = meta.get("toolUsePromptTokenCount")
    if isinstance(tool, int) and tool > 0:
        out["tool_use_prompt"] = tool
    return out


def openai_counters(usage: dict[str, Any]) -> dict[str, Any]:
    """Billing counters from one Realtime `response.done.response.usage` (input_token_details / output_token_details).

    `input_tokens` includes the cached ones, so the cached amount is moved out of `input` into `cached`. Output
    tokens not itemised by modality (reasoning is not itemised in the docs read) are kept as `thoughts`, which the
    price table bills at the text output rate. Per-response semantics and reasoning accounting are unverified.
    """
    out: dict[str, Any] = {"input": {}, "output": {}, "cached": {}}
    det = usage.get("input_token_details") if isinstance(usage.get("input_token_details"), dict) else {}
    cached = det.get("cached_tokens_details") if isinstance(det.get("cached_tokens_details"), dict) else {}
    for src, modality in (("text_tokens", "TEXT"), ("audio_tokens", "AUDIO"), ("image_tokens", "IMAGE")):
        total, hit = det.get(src), cached.get(src)
        hit = hit if isinstance(hit, int) and not isinstance(hit, bool) and hit > 0 else 0
        if isinstance(total, int) and not isinstance(total, bool):
            _add(out["input"], modality, total - hit)
        _add(out["cached"], modality, hit)
    odet = usage.get("output_token_details") if isinstance(usage.get("output_token_details"), dict) else {}
    for src, modality in (("text_tokens", "TEXT"), ("audio_tokens", "AUDIO")):
        _add(out["output"], modality, odet.get(src))
    total_in, total_out = usage.get("input_tokens"), usage.get("output_tokens")
    if isinstance(total_in, int) and not isinstance(total_in, bool):
        gap = total_in - sum(out["input"].values()) - sum(out["cached"].values())
        if gap > 0:
            out["unclassified_input"] = gap
    if isinstance(total_out, int) and not isinstance(total_out, bool):
        gap = total_out - sum(out["output"].values())
        if gap > 0:
            out["thoughts"] = gap
    return out


def delta(cur: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """cur - base per counter, floored at 0 (for cumulative-per-socket reports)."""
    out: dict[str, Any] = {}
    for direction in ("input", "output", "cached"):
        out[direction] = {m: max(0, n - (base.get(direction) or {}).get(m, 0)) for m, n in (cur.get(direction) or {}).items()}
    for name in ("thoughts", "unclassified_input", "tool_use_prompt"):
        if cur.get(name):
            out[name] = max(0, cur[name] - (base.get(name) or 0))
    return out


def add_tokens(data: dict[str, Any], day: str, key: str, counters: dict[str, Any]) -> None:
    b = _bucket(data, day, key)
    tokens = b.setdefault("tokens", {})
    for direction in ("input", "output", "cached"):
        for modality, n in (counters.get(direction) or {}).items():
            _add(tokens.setdefault(direction, {}), modality, n)
    for name in ("thoughts", "unclassified_input", "tool_use_prompt"):
        _add(tokens, name, counters.get(name))
    b["turns"] = int(b.get("turns") or 0) + 1


def add_reported(data: dict[str, Any], day: str, key: str, report: dict[str, Any]) -> None:
    """Numeric fields a vendor reported (e.g. Grok response.done usage), kept unpriced."""
    rep = _bucket(data, day, key).setdefault("reported", {})
    for name, n in _flatten(report).items():
        if n > 0:
            rep[name[:60]] = round(rep.get(name[:60], 0) + n, 4)


def _flatten(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, name + "."))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[name] = v
    return out


def minutes_on(data: dict[str, Any], day: str) -> float:
    return round(sum(float(b.get("minutes") or 0.0) for b in (data["days"].get(day) or {}).values()), 4)


def _merge(acc: dict[str, Any], b: dict[str, Any]) -> None:
    for name in ("minutes",):
        acc[name] = round(acc.get(name, 0.0) + float(b.get(name) or 0.0), 4)
    for name in ("sessions", "turns"):
        acc[name] = acc.get(name, 0) + int(b.get(name) or 0)
    if b.get("tokens"):
        add_tokens_into = acc.setdefault("tokens", {})
        for direction in ("input", "output", "cached"):
            for modality, n in (b["tokens"].get(direction) or {}).items():
                _add(add_tokens_into.setdefault(direction, {}), modality, n)
        for name in ("thoughts", "unclassified_input", "tool_use_prompt"):
            _add(add_tokens_into, name, b["tokens"].get(name))
    for name, n in (b.get("reported") or {}).items():
        acc.setdefault("reported", {})[name] = round(acc.get("reported", {}).get(name, 0) + n, 4)


def summary(data: dict[str, Any], today: _dt.date) -> dict[str, Any]:
    """Per model: today / this month / total counters plus the read-time cost estimate."""
    day = today.isoformat()
    month = day[:7]
    models: dict[str, dict[str, Any]] = {}
    for d, buckets in sorted(data["days"].items()):
        for key, b in buckets.items():
            row = models.setdefault(key, {"today": {}, "month": {}, "total": {}})
            _merge(row["total"], b)
            if d[:7] == month:
                _merge(row["month"], b)
            if d == day:
                _merge(row["today"], b)
    for key, row in models.items():
        for period in ("today", "month", "total"):
            row[period]["cost"] = (pricing.cost(key, row[period]) if key != LEGACY
                                   else {"usd": None, "unknown": ["minutes recorded before per-provider tracking"], "basis": "unknown"})
    return {
        "models": models,
        "pricesChecked": pricing.PRICES_CHECKED,
        "pricesStale": pricing.stale(today),
        "staleAfterDays": pricing.STALE_AFTER_DAYS,
        "sources": pricing.SOURCES,
        "vendorUsagePages": pricing.VENDOR_USAGE_PAGES,
        "tooltip": pricing.ESTIMATE_TOOLTIP,
    }
