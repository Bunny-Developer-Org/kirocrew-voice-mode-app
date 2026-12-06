"""Diagnostics for backend.log: release identity, process lifecycle, and page-side client log lines.

backend.log is the gateway's capture of this process's stderr (data/logs/backend.log), so plain logging lands there.
Every lifecycle line carries ``v=<app.json version> build=<ui/dist/build.mjs BUILD>``.

The host gives an app backend no enable/disable/restart hook (no manifest field or env var for it in the installed
apps/backend.py; the gateway starts ``python backend/main.py`` and stops it with SIGTERM to its process group).
So a disable, an app update and a host restart all look the same from here: a stop by signal, then a new start.
SIGKILL cannot be caught and leaves no stop line; the next start line then has no matching stop before it.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_CTRL = re.compile(r"[\x00-\x1f\x7f]+")
_TOKENISH = re.compile(r"(?i)(bearer\s+\S+|AIza[0-9A-Za-z_\-]{20,}|xai-[A-Za-z0-9]{16,}|sk-[A-Za-z0-9]{16,})")

CLIENT_MAX_BODY = 4096
CLIENT_PER_MINUTE = 30
MSG_MAX = 200
FRAME_MAX = 160
FRAMES = 3
KEYS_MAX = 40


def app_version(root: Path = ROOT) -> str:
    try:
        return str(json.loads((root / "app.json").read_text("utf-8")).get("version", "?"))[:20]
    except (OSError, ValueError):
        return "?"


def ui_build(root: Path = ROOT) -> str:
    try:
        m = re.search(r"export const BUILD = '([^']{1,40})'", (root / "ui" / "dist" / "build.mjs").read_text("utf-8"))
    except OSError:
        return "?"
    return m.group(1) if m else "?"


def identity(root: Path = ROOT) -> str:
    return f"v={app_version(root)} build={ui_build(root)}"


def _clean(value: Any, limit: int) -> str:
    text = _CTRL.sub(" ", str(value if value is not None else ""))
    return _TOKENISH.sub("<redacted>", text).strip()[:limit]


def client_line(data: dict[str, Any]) -> str:
    """One short backend.log line from a page payload. Unknown fields are dropped; everything is clipped."""
    stack = data.get("stack") if isinstance(data.get("stack"), list) else []
    keys = data.get("keys") if isinstance(data.get("keys"), list) else []
    parts = [
        f"build={_clean(data.get('build'), 40) or '?'}",
        f"page={_clean(data.get('page'), 16) or '?'}",
        f"module={_clean(data.get('module'), 32) or '?'}",
        f"event={_clean(data.get('event'), 24) or '?'}",
        f"storeBuild={_clean(data.get('storeBuild'), 40) or '-'}",
    ]
    msg = _clean(data.get("msg"), MSG_MAX)
    if msg:
        parts.append(f"msg={json.dumps(msg)}")
    frames = [_clean(f, FRAME_MAX) for f in stack[:FRAMES]]
    if any(frames):
        parts.append("stack=" + json.dumps(frames))
    names = [_clean(k, 32) for k in keys[:KEYS_MAX] if isinstance(k, str)]
    if names:
        parts.append("keys=" + ",".join(names))
    return "client: " + " ".join(parts)


class RateLimit:
    """At most ``n`` events per ``window`` seconds; a dropped event is counted, not logged."""

    def __init__(self, n: int = CLIENT_PER_MINUTE, window: float = 60.0, clock: Any = time.monotonic) -> None:
        self.n, self.window, self._clock = n, window, clock
        self._times: list[float] = []
        self.dropped = 0

    def allow(self) -> bool:
        now = self._clock()
        self._times = [t for t in self._times if now - t < self.window]
        if len(self._times) >= self.n:
            self.dropped += 1
            return False
        self._times.append(now)
        return True
