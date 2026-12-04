"""Request authentication for the Voice Mode backend.

Three independent checks, all fail-closed:

1. Proxied HTTP routes (``/api/*``) must carry the gateway's replay-proof v2
   signature (``X-KiroCrew-Proxy-V2`` + ``X-KiroCrew-Proxy-Nonce``). Sensitive
   routes also need a signed ``X-KiroCrew-Principal`` claim of kind
   ``owner-session`` (manifest ``backend.signedPrincipal: true``).
2. The loopback WebSocket ``/ws`` is not proxied, so it cannot carry a proxy
   signature. It needs (a) an ``Origin`` equal to the dashboard's ``localhost``
   origin and (b) a single-use, 30 s ticket minted by a route that passed (1).
3. A ticket is a 32-byte random value, kept only as a SHA-256 digest.

The signing formats are a re-implementation of
``kiro_crew/apps/proxy_auth.py`` (installed 0.15.0rc2, read 2026-12-04) so the
backend does not depend on ``kiro_crew`` being importable under the app
isolation. ``tests/test_auth.py`` checks parity against that module when it is
importable and skips that one test otherwise.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

MAX_SKEW_SECONDS = 60
TICKET_TTL_SECONDS = 30
TICKET_MAX_LIVE = 64
PRINCIPAL_OWNER_SESSION = "owner-session"
_KINDS = frozenset({"owner-session", "app-token", "agent-tool", "none"})
_CLAIM_KEYS = frozenset({"version", "kind", "ownerId", "issuedAt", "requestId"})
_PRINCIPAL_DOMAIN = "kirocrew-proxy-principal-v1"
_MAX_PRINCIPAL_HEADER_BYTES = 4096


def _is_request_id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 32
        and all(c in "0123456789abcdef" for c in value)
    )


def _eq(a: str, b: str) -> bool:
    # Bytes, so a non-ASCII attacker-chosen header cannot raise TypeError.
    return hmac.compare_digest(
        a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass")
    )


class ReplayCache:
    """Remember accepted ids until their freshness window closes (refuse when full)."""

    def __init__(self, max_entries: int = 4096) -> None:
        self._max = max_entries
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def accept(self, key: str, *, expires_at: float, now: float) -> bool:
        with self._lock:
            for k in [k for k, exp in self._seen.items() if exp < now]:
                del self._seen[k]
            if key in self._seen or len(self._seen) >= self._max:
                return False
            self._seen[key] = expires_at
            return True


def sign_v2(*, secret: str, ts: int, nonce: str, method: str, target: str, body: bytes) -> str:
    """Build ``X-KiroCrew-Proxy-V2`` (``<ts>:<hmac>``). Used by tests to play the gateway."""
    if not secret or not _is_request_id(nonce):
        raise ValueError("invalid v2 input")
    msg = f"v2:{ts}:{nonce}:{method}:{target}:{hashlib.sha256(body or b'').hexdigest()}"
    return f"{ts}:{hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()}"


def verify_v2(
    header: str,
    nonce: str,
    *,
    method: str,
    target: str,
    body: bytes,
    cache: ReplayCache,
    secret: str,
    now: float | None = None,
) -> bool:
    if not secret or not header or not _is_request_id(nonce):
        return False
    ts_str, _, sig = header.partition(":")
    if not (ts_str.isascii() and ts_str.isdigit()) or len(ts_str) > 12 or not sig:
        return False
    clock = time.time() if now is None else now
    ts = int(ts_str)
    if not clock - MAX_SKEW_SECONDS <= ts <= clock + MAX_SKEW_SECONDS:
        return False
    expected = sign_v2(secret=secret, ts=ts, nonce=nonce, method=method, target=target, body=body)
    if not _eq(expected, header):
        return False
    return cache.accept(nonce, expires_at=ts + MAX_SKEW_SECONDS, now=clock)


@dataclass(frozen=True)
class Claim:
    kind: str
    owner_id: str
    issued_at: int
    request_id: str


def _b64d(s: str) -> bytes:
    return base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_", validate=True)


def _principal_sig(secret: str, encoded: str, issued_at: int, method: str, target: str, body: bytes) -> str:
    msg = "\n".join(
        (_PRINCIPAL_DOMAIN, str(issued_at), method, target, hashlib.sha256(body or b"").hexdigest(), encoded)
    )
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def sign_principal(
    *, kind: str, owner_id: str, method: str, target: str, body: bytes, secret: str,
    now: float | None = None, request_id: str | None = None,
) -> str:
    """Build ``X-KiroCrew-Principal``. Used by tests to play the gateway."""
    issued = int(time.time() if now is None else now)
    rid = request_id or secrets.token_hex(16)
    payload = {"version": 1, "kind": kind, "ownerId": owner_id, "issuedAt": issued, "requestId": rid}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    enc = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return f"{enc}.{_principal_sig(secret, enc, issued, method, target, body)}"


def verify_principal(
    header: str,
    *,
    method: str,
    target: str,
    body: bytes,
    cache: ReplayCache,
    secret: str,
    now: float | None = None,
) -> Claim | None:
    if not secret or not header or "." not in header:
        return None
    if len(header.encode("utf-8", "surrogatepass")) > _MAX_PRINCIPAL_HEADER_BYTES:
        return None
    enc, _, sig = header.rpartition(".")
    if not enc or not sig:
        return None
    try:
        payload = json.loads(_b64d(enc))
    except (ValueError, UnicodeError):
        return None
    if not isinstance(payload, dict) or set(payload) != _CLAIM_KEYS:
        return None
    kind, owner, issued, rid = payload["kind"], payload["ownerId"], payload["issuedAt"], payload["requestId"]
    if payload["version"] != 1 or not isinstance(kind, str) or kind not in _KINDS:
        return None
    if isinstance(issued, bool) or not isinstance(issued, int):
        return None
    if not isinstance(owner, str) or len(owner) > 256 or not _is_request_id(rid):
        return None
    if (kind == PRINCIPAL_OWNER_SESSION) != bool(owner):
        return None
    clock = time.time() if now is None else now
    if not clock - MAX_SKEW_SECONDS <= issued <= clock + MAX_SKEW_SECONDS:
        return None
    if not _eq(_principal_sig(secret, enc, issued, method, target, body), sig):
        return None
    if not cache.accept(rid, expires_at=issued + MAX_SKEW_SECONDS, now=clock):
        return None
    return Claim(kind, owner, issued, rid)


class TicketStore:
    """Single-use WebSocket tickets: 32 random bytes, 30 s TTL, stored as digests."""

    def __init__(self, ttl: float = TICKET_TTL_SECONDS, max_live: int = TICKET_MAX_LIVE) -> None:
        self._ttl = ttl
        self._max = max_live
        self._live: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _digest(ticket: str) -> str:
        return hashlib.sha256(ticket.encode("utf-8", "surrogatepass")).hexdigest()

    def mint(self, now: float | None = None) -> str | None:
        clock = time.monotonic() if now is None else now
        with self._lock:
            for k in [k for k, exp in self._live.items() if exp < clock]:
                del self._live[k]
            if len(self._live) >= self._max:
                return None
            ticket = secrets.token_urlsafe(32)
            self._live[self._digest(ticket)] = clock + self._ttl
            return ticket

    def consume(self, ticket: str, now: float | None = None) -> bool:
        clock = time.monotonic() if now is None else now
        if not isinstance(ticket, str) or not ticket:
            return False
        with self._lock:
            exp = self._live.pop(self._digest(ticket), None)
        return exp is not None and exp >= clock


def allowed_ws_origin(origin: str | None, gateway_origin: str) -> bool:
    """True only for ``http://localhost:<dashboard port>``.

    The page that owns the microphone is served from the ``localhost`` form of
    the dashboard origin (the desktop shell grants mic only there), so that is
    the only origin accepted, even when the gateway origin env uses 127.0.0.1.
    A browser always sends Origin on a WebSocket upgrade; a missing Origin is
    refused (a non-browser local process).
    """
    if not origin or origin == "null":
        return False
    try:
        gw = urlsplit(gateway_origin)
        og = urlsplit(origin)
        gw_port = gw.port
        og_port = og.port
    except ValueError:
        return False
    if gw.scheme != "http" or not gw_port:
        return False
    return (
        og.scheme == "http"
        and og.hostname == "localhost"
        and og_port == gw_port
        and not og.path.strip("/")
        and not og.query
        and not og.fragment
        and og.username is None
    )


def ticket_from_subprotocols(header: str | None) -> str:
    """Extract ``<t>`` from a ``vm-ticket.<t>`` entry of Sec-WebSocket-Protocol."""
    if not header:
        return ""
    offered = [p.strip() for p in header.split(",")]
    if "vm.v1" not in offered:
        return ""
    for p in offered:
        if p.startswith("vm-ticket."):
            return p[len("vm-ticket."):]
    return ""
