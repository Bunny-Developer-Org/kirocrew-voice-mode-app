"""Gateway client: app-token exchange plus the three calls the broker may make.

The ONLY gateway paths this module can reach (a test greps this file):

    POST /api/apps/<name>/token      exchange X-App-Secret for an app token
    GET  /api/chat/slots             list sessions
    GET  /api/chat/slots/<key>       read a session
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
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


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
            if status != 200:
                # Status only: the body of a refusal may echo request content.
                raise GatewayError(f"{method} {path.split('?')[0]} -> HTTP {status}", status)
            return data
        raise GatewayError("unreachable")  # pragma: no cover

    async def list_slots(self) -> list[dict[str, Any]]:
        data = await self._call("GET", "/api/chat/slots")
        rows = data.get("slots") if isinstance(data, dict) else data
        out = [r for r in (normalize_slot_row(x) for x in (rows or [])) if r]
        return out

    async def get_slot(self, key: str, limit: int = 3) -> dict[str, Any]:
        data = await self._call("GET", f"/api/chat/slots/{quote(key, safe='')}", params={"limit": limit})
        detail = normalize_slot_detail(data)
        detail["key"] = detail["key"] or key
        return detail

    async def send_chat(self, key: str, text: str) -> dict[str, Any]:
        """POST /api/chat. While the session is busy an app's send is QUEUED (it never steers a running turn;
        only a person's send steers: dashboard/chat_api/chat_send.py:354,1109-1124 and the queue reply at :1276)."""
        data = await self._call("POST", "/api/chat", json_body={"slot": key, "message": text})
        return {"queued": bool(isinstance(data, dict) and data.get("queued") is True)}
