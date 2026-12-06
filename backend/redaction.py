"""Central log redaction: one function for every line that reaches data/logs/backend.log or a diagnostics bundle.

backend.log is this process's stderr as captured by the gateway, so `install()` puts redaction in three places:
the logging Formatter (every logger, tracebacks included), Python warnings (captureWarnings) and a line filter on
sys.stderr itself (anything printed directly). The bundle runs the same function again over what it reads.

What is redacted
  * known secret VALUES read at runtime: the provider API keys in secrets/keys.json and KIROCREW_PROXY_SECRET
  * key and token shapes: Google `AIza...`, xAI `xai-...`, `sk-...`, GitHub `gh?_...`, JWTs, `Bearer ...`,
    `Authorization:`/`Cookie:`/`x-goog-api-key` header values, `key=`/`token=`/`ticket=`/`nonce=`/`secret=` params,
    and long hex/base64url runs (tickets, nonces, signatures)
  * e-mail addresses; IPv4 addresses other than 127.x / 0.0.0.0
  * home-directory paths: /Users/<name>, /home/<name>, C:\\Users\\<name>  ->  ~
What stays (troubleshooting value): error classes, HTTP status and gateway code tokens, vendor close codes,
timings, state transitions, build ids, page ids, provider names, 8-character session-key suffixes.
Transcripts, utterances, session titles, message bodies and device labels are never logged at the source; no
pattern can recognise free text, so this module is the second line, not the first.
"""

from __future__ import annotations

import io
import logging
import os
import re
import sys
import time
from typing import Callable, Iterable

HOME_RE = re.compile(r"(?:/Users|/home)/[^/\s'\"]+|[A-Za-z]:\\\\?Users\\\\?[^\\\s'\"]+")
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(authorization|cookie|set-cookie|x-goog-api-key|x-kirocrew-[a-z0-9-]+)(\s*[:=]\s*)[^\s,;]+(?:\s+[^\s,;]+)?"), r"\1\2[redacted]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [redacted]"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[redacted-key]"),
    (re.compile(r"\bxai-[A-Za-z0-9_\-]{12,}"), "[redacted-key]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "[redacted-key]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[redacted-key]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), "[redacted-jwt]"),
    (re.compile(r"(?i)\b(api[_-]?key|key|token|ticket|nonce|secret|password|sig(?:nature)?)(\s*[=:]\s*)[\"']?[^\s\"'&,;]{6,}"), r"\1\2[redacted]"),
    (re.compile(r"vm-ticket\.[A-Za-z0-9_\-]+"), "vm-ticket.[redacted]"),
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), "[redacted-hex]"),
    (re.compile(r"\b[A-Za-z0-9_\-]{40,}\b"), "[redacted-token]"),
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[email]"),
)
_IPV4 = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b")


def _ip(m: re.Match[str]) -> str:
    return m.group(0) if m.group(1) == "127" or m.group(0) == "0.0.0.0" else "[ip]"


class Redactor:
    """Patterns plus known secret values. ``secrets`` is called at most every ``ttl`` seconds."""

    def __init__(self, secrets: Callable[[], Iterable[str]] | None = None, ttl: float = 5.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._secrets_fn = secrets
        self._ttl, self._clock = ttl, clock
        self._known: list[str] = []
        self._at = -1e9

    def _values(self) -> list[str]:
        now = self._clock()
        if self._secrets_fn is not None and now - self._at > self._ttl:
            self._at = now
            try:
                vals = {v for v in self._secrets_fn() if isinstance(v, str) and len(v) >= 6}
            except Exception:  # a broken secrets store must not break logging
                vals = set()
            self._known = sorted(vals, key=len, reverse=True)
        return self._known

    def __call__(self, text: str) -> str:
        out = str(text)
        for v in self._values():
            if v in out:
                out = out.replace(v, "[secret]")
        out = HOME_RE.sub("~", out)
        for pat, repl in _PATTERNS:
            out = pat.sub(repl, out)
        return _IPV4.sub(_ip, out)


def default_secrets(settings: object | None) -> Callable[[], list[str]]:
    def read() -> list[str]:
        vals = [os.environ.get("KIROCREW_PROXY_SECRET", ""), os.environ.get("KIROCREW_GATEWAY_ORIGIN_PROOF", "")]
        if settings is not None:
            vals += list(settings._read_keys().values())
        return vals
    return read


class RedactingFormatter(logging.Formatter):
    def __init__(self, redact: Redactor, fmt: str | None = None) -> None:
        super().__init__(fmt)
        self.redact = redact

    def format(self, record: logging.LogRecord) -> str:
        return self.redact(super().format(record))


class RedactingStream(io.TextIOBase):
    """Line-redacting wrapper for sys.stderr (direct prints, default tracebacks)."""

    def __init__(self, inner: io.TextIOBase, redact: Redactor) -> None:
        self._inner, self._redact, self._buf = inner, redact, ""

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._inner.write(self._redact(line) + "\n")
        return len(s)

    def flush(self) -> None:
        if self._buf:
            self._inner.write(self._redact(self._buf))
            self._buf = ""
        self._inner.flush()


LOG_FORMAT = "%(asctime)s %(name)s %(levelname)s %(message)s"


def bootstrap() -> None:
    """Pattern-only redaction from the first line of the process, before any other backend module is imported, so
    warnings emitted while modules compile (SyntaxWarning, DeprecationWarning) cannot print a raw home path.
    main() later calls install() again with the redactor that also knows the saved key values."""
    install(Redactor())


def install(redact: Redactor, *, level: int = logging.INFO, stream: io.TextIOBase | None = None) -> logging.Handler:
    """Root logging through the redacting formatter; warnings and raw stderr redacted too. Safe to call twice: the
    second call (with the secrets-aware redactor) swaps the redactor of the existing stderr wrapper."""
    if stream is None:
        if isinstance(sys.stderr, RedactingStream):
            sys.stderr._redact = redact
        else:
            sys.stderr = RedactingStream(sys.stderr, redact)  # type: ignore[assignment]
        stream = sys.stderr
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter(redact, LOG_FORMAT))
    root.addHandler(handler)
    root.setLevel(level)
    logging.captureWarnings(True)
    return handler
