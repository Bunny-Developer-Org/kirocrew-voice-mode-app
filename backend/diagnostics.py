"""Diagnostics bundle for bug reports: identity, platform, non-secret settings and redacted log lines.

Everything in the bundle passes through backend.redaction (again, even though backend.log is already redacted
when written: lines written before 0.1.2, or by the gateway itself, were not).
"""

from __future__ import annotations

import importlib.util
import platform
import re
from collections import deque
from pathlib import Path
from typing import Any

from . import lifecycle
from .redaction import HOME_RE, Redactor

LOG_TAIL = 300
NOTABLE = 80
REPO_URL = "https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app"
NEW_ISSUE_URL = REPO_URL + "/issues/new/choose"
_NOTABLE_RE = re.compile(r"lifecycle:|client:|ERROR|WARNING|Traceback|failed|refused|crash")
# Settings that are safe to share. Not included: API keys (not even last4), outputDeviceId (only set/unset).
SAFE_SETTINGS = ("provider", "geminiTier", "language", "transcriptionLanguages", "followSpokenLanguage",
                 "confirmBeforeSending", "allowOtherSessions", "audioOutput", "voiceName", "idleMinutes",
                 "dailyCapMinutes", "soundCues", "greeting")

HEADER = """Voice Mode diagnostics bundle (redacted)
What is in it: app version and build, KiroCrew version, OS, provider, non-secret settings, whether each API key
is set (yes/no), and the last {tail} lines of backend.log plus notable lines (lifecycle, client, errors).
What is not: API keys or any part of them, tokens, tickets, nonces, cookies, transcripts or anything you said,
session titles or messages, e-mail addresses, device names, your user name (home paths are shown as ~),
non-loopback IP addresses. Review it before posting; never paste API keys into an issue.
"""


def kirocrew_version() -> str:
    """Read kiro_crew's __version__ from its source without importing it (the import has side effects)."""
    try:
        spec = importlib.util.find_spec("kiro_crew")
        if spec is None or not spec.origin:
            return "unknown"
        m = re.search(r'^__version__ = "([^"]{1,40})"', Path(spec.origin).read_text("utf-8"), re.M)
        return m.group(1) if m else "unknown"
    except Exception:
        return "unknown"


def log_path(settings: Any) -> Path:
    return Path(settings.root) / "logs" / "backend.log"


def short_path(path: Path | str) -> str:
    return HOME_RE.sub("~", str(path), count=1)


def _tail(path: Path, n: int) -> tuple[list[str], list[str]]:
    last: deque[str] = deque(maxlen=n)
    notable: deque[str] = deque(maxlen=NOTABLE)
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")[:1000]
                last.append(line)
                if _NOTABLE_RE.search(line):
                    notable.append(line)
    except OSError:
        return [], []
    return list(last), list(notable)


def bundle(settings: Any, redact: Redactor, *, tail: int = LOG_TAIL) -> dict[str, Any]:
    cfg = settings.get_config()
    keys = settings.public_view()
    safe = {k: cfg[k] for k in SAFE_SETTINGS if k in cfg}
    safe["outputDevice"] = "chosen device" if cfg.get("outputDeviceId") else "system default"
    path = log_path(settings)
    last, notable = _tail(path, tail)
    lines = [
        HEADER.format(tail=tail).rstrip(),
        "",
        f"app: voice-mode {lifecycle.identity()}",
        f"kirocrew: {kirocrew_version()}",
        f"os: {platform.system()} {platform.release()} ({platform.machine()}), python {platform.python_version()}",
        f"provider: {cfg.get('provider')}",
        "keys set: " + ", ".join(f"{p}={'yes' if v.get('set') else 'no'}" for p, v in keys.items()),
        "settings: " + ", ".join(f"{k}={safe[k]}" for k in sorted(safe)),
        f"log file: {short_path(path)}",
        "",
        f"--- notable lines (last {NOTABLE}) ---",
        *notable,
        "",
        f"--- last {len(last)} lines of backend.log ---",
        *last,
    ]
    text = "\n".join(redact(line) for line in lines) + "\n"
    return {"text": text, "logPath": str(path), "logPathShort": short_path(path), "newIssueUrl": NEW_ISSUE_URL}
