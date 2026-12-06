"""Gateway client: app-token exchange plus the three calls the broker may make.

The ONLY gateway paths this module can reach (a test greps this file):

    POST /api/apps/<name>/token      exchange X-App-Secret for an app token
    GET  /api/chat/slots             list sessions (also the only read of ONE owner session, see get_slot)
    POST /api/chat                   send one turn into a session

There is no approval, approval-mode, question-card, agent or persona call, and
none may be added: ``permissions.sessionApproval`` also covers those on the
owner's sessions (``dashboard/session_approval_refusal.py``).

Response shapes of the slot routes are not documented; the normalizers below
read defensively and are marked unverified in the spike report (plan step 5).
The app token goes in the ``token`` query parameter, as the shipped dev-fleet
app does (``app-sources/dev-fleet/backend/pointer_broker.py``).
"""

from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Protocol
from urllib.parse import quote

Transport = Callable[..., Awaitable[tuple[int, Any]]]


class GatewayError(Exception):
    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code  # the gateway's machine-readable `code` (e.g. slot_not_found), never free text

    def diag(self) -> str:
        """Short, diagnosable form for the page and the model: class, HTTP status, gateway code."""
        bits = [str(self)]
        if self.code and self.code not in str(self):
            bits.append(f"code={self.code}")
        return " ".join(bits)[:200]


_CODE_RE = __import__("re").compile(r"^[a-z0-9_]{1,64}$")
SESSION_PREFIX = "dashboard:"


def slot_key(session_key: str) -> str:
    """The dashboard SLOT key for a session key.

    The session-control host hands a chip `session.sessionKey` = `dashboard:<slot key>` (static/dist first-load-0
    `a0(e){return e?(backtick)dashboard:${e}(backtick):(empty)}`), while `/api/chat` and the slot list speak slot keys
    (`chat-172-...`; dashboard/chat_api/chat_send.py `body.get("slot")`, chat_utils_slots._history_key_for adds the
    prefix). Sending the session key made every call address a slot that does not exist (404 slot_not_found).
    """
    key = (session_key or "").strip()
    return key[len(SESSION_PREFIX):] if key.startswith(SESSION_PREFIX) else key


class GatewayPort(Protocol):
    async def list_slots(self) -> list[dict[str, Any]]: ...
    async def get_slot(self, key: str, limit: int = 3) -> dict[str, Any]: ...
    async def send_chat(self, key: str, text: str) -> dict[str, Any]: ...


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict):
                t = p.get("text") or p.get("content")
                if isinstance(t, str):
                    parts.append(t)
        return "\n".join(parts)
    return ""


def normalize_slot_row(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    key = row.get("key") or row.get("slot") or row.get("id")
    if not isinstance(key, str) or not key:
        return None
    title = row.get("title") or row.get("name") or row.get("label") or key
    return {
        "key": key,
        "title": str(title)[:120],
        "running": bool(row.get("running")),
        "pending_approval": bool(row.get("pending_approval")),
        "last_activity": row.get("last_activity") or row.get("updated_at") or 0,
    }


def normalize_slot_detail(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise GatewayError("unexpected slot response shape")
    row = normalize_slot_row(data) or {"key": "", "title": "", "running": False, "pending_approval": False}
    msgs = data.get("messages")
    last = ""
    last_error = ""
    unresolved_permission = False
    if isinstance(msgs, list):
        for m in reversed(msgs):
            if isinstance(m, dict) and m.get("role") in ("assistant", "agent"):
                last = _text_of(m.get("content", m.get("text", "")))
                if last:
                    break
        # The dashboard bundle treats `role == "permission"` with `meta.resolved` falsy as a pending tool approval
        # (static/dist main chunk: `e.role===\`permission\`&&!e.meta?.resolved`). Announce-only; nothing here answers it.
        for m in msgs[-6:]:
            if not isinstance(m, dict):
                continue
            meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
            if m.get("role") == "permission" and not meta.get("resolved"):
                unresolved_permission = True
            if m.get("role") == "error" or meta.get("error"):  # unverified field names; best effort
                last_error = _text_of(m.get("content", m.get("text", ""))) or "error"
    queue = data.get("queue")
    total = data.get("total")
    row["pending_approval"] = bool(row["pending_approval"] or unresolved_permission)
    return {**row, "last_assistant": last, "activity": data.get("activity"),
            "total": total if isinstance(total, int) and not isinstance(total, bool) else None,
            "queue_len": len(queue) if isinstance(queue, list) else 0, "last_error": last_error[:300]}


def normalize_list_row_detail(raw: dict[str, Any]) -> dict[str, Any]:
    """Detail view built from one slot-list row (field names: dashboard/slot_projection.py to_dict)."""
    row = normalize_slot_row(raw) or {"key": "", "title": "", "running": False, "pending_approval": False}
    count = raw.get("messages")
    total = count if isinstance(count, int) and not isinstance(count, bool) else (len(count) if isinstance(count, list) else None)
    queue = raw.get("queue_depth")
    last = raw.get("last_message")
    err = ""
    # shortcut: the list has no error field; a sign-in interruption is the one failure it names. Unverified live.
    if raw.get("interrupted_by_sign_in"):
        err = "the session stopped: sign-in needed"
    return {
        **row,
        "pending_approval": bool(raw.get("pending_approval") or raw.get("pending_approval_info")),
        "last_assistant": last if isinstance(last, str) else "",
        "total": total,
        "queue_len": queue if isinstance(queue, int) and not isinstance(queue, bool) else 0,
        "last_error": err,
        "activity": raw.get("last_activity_ts"),
    }


class GatewayClient:
    def __init__(self, *, base: str, app_name: str, secret: str, transport: Transport) -> None:
        self._base = base.rstrip("/")
        self._app = app_name
        self._secret = secret
        self._transport = transport
        self._token: str | None = None
        self._token_exp = 0.0

    async def _ensure_token(self, force: bool = False) -> str:
        if self._token and not force and time.monotonic() < self._token_exp:
            return self._token
        status, data = await self._transport(
            "POST", f"{self._base}/api/apps/{quote(self._app)}/token",
            headers={"X-App-Secret": self._secret},
        )
        token = data.get("token") if isinstance(data, dict) else None
        if status != 200 or not isinstance(token, str) or not token:
            raise GatewayError(f"app token exchange failed (HTTP {status})", status)
        expires = data.get("expires_in") if isinstance(data, dict) else None
        ttl = float(expires) if isinstance(expires, (int, float)) and expires > 30 else 300.0
        self._token, self._token_exp = token, time.monotonic() + ttl - 20
        return token

    async def _call(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                    json_body: dict[str, Any] | None = None) -> Any:
        for attempt in (0, 1):
            token = await self._ensure_token(force=attempt == 1)
            status, data = await self._transport(
                method, f"{self._base}{path}",
                params={**(params or {}), "token": token}, json=json_body,
            )
            if status in (401, 403) and attempt == 0:
                continue
            if status not in (200, 202):  # 202: accepted, waiting for fair admission (chat_send.py ~1923)
                # Status and the gateway's `code` token only: the body of a refusal may echo request content.
                code = data.get("code") if isinstance(data, dict) else ""
                code = code if isinstance(code, str) and _CODE_RE.match(code) else ""
                raise GatewayError(f"{method} {path.split('?')[0]} -> HTTP {status}" + (f" {code}" if code else ""),
                                   status, code)
            return data
        raise GatewayError("unreachable")  # pragma: no cover

    async def list_slots(self) -> list[dict[str, Any]]:
        data = await self._call("GET", "/api/chat/slots")
        rows = data.get("slots") if isinstance(data, dict) else data
        out = [r for r in (normalize_slot_row(x) for x in (rows or [])) if r]
        return out

    async def get_slot(self, key: str, limit: int = 3) -> dict[str, Any]:
        """State of ONE owner session, read from the session LIST.

        The per-slot route `GET /api/chat/slots/{slot}` is closed to apps for any slot the app does not own: the
        ownership checkpoint (dashboard/slot_ownership.py, SLOT_ROUTE_POLICIES / `_route_decision` -> OWNER for
        every per-slot route except `/approve`; `deny_app_slot_access`: "app cannot access unscoped slots") answers
        a uniform 404 slot_not_found, whatever `permissions.sessionApproval` says. The list route is open to an app
        that declares `permissions.events: ["slots:user"]` (dashboard/chat_api/slot_detail.py api_chat_slots ->
        ws_event_scope.filter_slots_for_app) and its rows carry running, pending_approval, queue_depth, a message
        count and an 80-char `last_message` preview (dashboard/slot_projection.py to_dict). So reads use the list.
        """
        key = slot_key(key)
        data = await self._call("GET", "/api/chat/slots")
        rows = data.get("slots") if isinstance(data, dict) else data
        for raw in rows or []:
            if not isinstance(raw, dict):
                continue
            # Same aliases as normalize_slot_row: a row shape that lists slots must stay readable here.
            if (raw.get("key") or raw.get("slot") or raw.get("id")) == key:
                return normalize_list_row_detail(raw)
        raise GatewayError(f"session {key[-12:]} not in the app's session list", 404, "slot_not_visible")

    async def send_chat(self, key: str, text: str) -> dict[str, Any]:
        """POST /api/chat. While the session is busy an app's send is QUEUED (it never steers a running turn;
        only a person's send steers: dashboard/chat_api/chat_send.py:354,1109-1124 and the queue reply at :1276)."""
        # ?ws=1: "WS mode: return JSON immediately, chunks delivered via WebSocket" (chat_send.py ~1451-1452 and the
        # receipt at ~1915-1925). Without it the reply is a text/event-stream that stays open until the session's
        # turn ends, which is what held the voice model's tool call (and the spoken ack) for up to 20 s.
        data = await self._call("POST", "/api/chat", params={"ws": "1"},
                                json_body={"slot": slot_key(key), "message": text})
        return {"queued": bool(isinstance(data, dict) and data.get("queued") is True)}
