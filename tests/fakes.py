"""Shared test doubles. Nothing here touches the network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

_EOF = object()


class FakeConnectionClosed(Exception):
    """Stands in for websockets' ConnectionClosed, which is NOT a ConnectionError subclass."""


class FakeSocket:
    def __init__(self, incoming: list[Any] | None = None) -> None:
        self.sent: list[Any] = []
        self.closed = False
        self.fail_send: Exception | None = None  # set to make every later send raise
        self._q: asyncio.Queue[Any] = asyncio.Queue()
        for m in incoming or []:
            self._q.put_nowait(json.dumps(m) if isinstance(m, dict) else m)

    async def send(self, data: Any) -> None:
        if self.fail_send is not None:
            raise self.fail_send
        self.sent.append(data)

    async def close(self) -> None:
        self.closed = True
        self._q.put_nowait(_EOF)

    def feed(self, msg: Any) -> None:
        self._q.put_nowait(json.dumps(msg) if isinstance(msg, dict) else msg)

    def __aiter__(self) -> "FakeSocket":
        return self

    async def __anext__(self) -> Any:
        m = await self._q.get()
        if m is _EOF:
            raise StopAsyncIteration
        return m

    def sent_json(self) -> list[dict[str, Any]]:
        return [json.loads(s) for s in self.sent if isinstance(s, str)]


class FakeConnector:
    """Hands out pre-built sockets in order and records (url, headers)."""

    def __init__(self, *sockets: FakeSocket) -> None:
        self._sockets = list(sockets)
        self.calls: list[tuple[str, dict[str, str]]] = []

    async def __call__(self, url: str, headers: dict[str, str]) -> FakeSocket:
        self.calls.append((url, dict(headers)))
        return self._sockets.pop(0)


class FakeGateway:
    def __init__(self, slots: list[dict[str, Any]] | None = None, details: dict[str, dict[str, Any]] | None = None) -> None:
        self.slots = slots if slots is not None else []
        self.details = details or {}
        self.sent: list[tuple[str, str]] = []
        self.fail_send = False
        self.queue_replies = False

    async def list_slots(self) -> list[dict[str, Any]]:
        return list(self.slots)

    async def get_slot(self, key: str, limit: int = 3) -> dict[str, Any]:
        base = next(s for s in self.slots if s["key"] == key)
        return {**base, "last_assistant": "", "total": None, "queue_len": 0, "last_error": "", **self.details.get(key, {})}

    async def send_chat(self, key: str, text: str) -> dict[str, Any]:
        from backend.gateway import GatewayError

        if self.fail_send:
            raise GatewayError("POST /api/chat -> HTTP 500", 500)
        self.sent.append((key, text))
        return {"queued": self.queue_replies}


class FakePage:
    def __init__(self) -> None:
        self.json: list[dict[str, Any]] = []
        self.bytes: list[bytes] = []

    async def send_json(self, obj: dict[str, Any]) -> None:
        self.json.append(obj)

    async def send_bytes(self, data: bytes) -> None:
        self.bytes.append(data)

    def of(self, t: str) -> list[dict[str, Any]]:
        return [m for m in self.json if m.get("t") == t]


def slot(key: str, title: str, *, running: bool = False, pending: bool = False, last: int = 0) -> dict[str, Any]:
    return {"key": key, "title": title, "running": running, "pending_approval": pending, "last_activity": last}
