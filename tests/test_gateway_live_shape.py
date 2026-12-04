"""Regression for the live failure "couldn't reach your session".

Root cause (installed 0.15.0rc2, read from code):
  1. The chip's `session.sessionKey` is `dashboard:<slot key>` (static/dist first-load-0 `a0`), but /api/chat and
     the slot list take the SLOT key. The backend sent the session key, so every call named a slot that does not
     exist -> 404 slot_not_found (the SEL shows the app's GET /api/chat/slots/dashboard:chat-172-... with no
     app_isolation row, which the checkpoint only omits for a name that matches no slot).
  2. Even with the right key, GET /api/chat/slots/{slot} is OWNER-only for apps (dashboard/slot_ownership.py,
     `_route_decision` -> OWNER, `deny_app_slot_access` "app cannot access unscoped slots"): 404 for every owner
     session, whatever permissions.sessionApproval says.
The fake gateway below enforces both rules, so the old client fails here the way it failed live.
"""

import asyncio
import unittest

from backend.gateway import GatewayClient, GatewayError, slot_key
from tests.test_broker import Harness

SLOT = "chat-172-1796392983"
SESSION = "dashboard:" + SLOT


class FakeGatewayHTTP:
    """Applies the two installed rules to an app token."""

    def __init__(self):
        self.calls = []
        self.rows = [{"key": SLOT, "title": "Untitled session", "running": False, "pending_approval": False,
                      "queue_depth": 0, "messages": 4, "last_message": "Settings > About shows the transcript."},
                     {"key": "chat-9", "title": "Other", "running": True, "messages": 2}]

    async def __call__(self, method, url, *, headers=None, params=None, json=None):
        path = url.split("http://gw", 1)[1]
        self.calls.append((method, path, json))
        if path == "/api/apps/voice-mode/token":
            return 200, {"token": "t", "expires_in": 600}
        if method == "GET" and path == "/api/chat/slots":
            return 200, list(self.rows)
        if method == "GET" and path.startswith("/api/chat/slots/"):
            return 404, {"error": "not found", "code": "slot_not_found"}  # OWNER policy: apps never read owner slots
        if method == "POST" and path == "/api/chat":
            if json.get("slot") not in {r["key"] for r in self.rows}:
                return 404, {"error": "not found", "code": "slot_not_found", "echo": json.get("message")}
            return 200, {"ok": True}
        return 404, {"code": "no_route"}


def client(fake):
    return GatewayClient(base="http://gw", app_name="voice-mode", secret="s", transport=fake)


class GatewayLiveShapeTests(unittest.TestCase):
    def test_slot_key_strips_only_the_dashboard_prefix(self):
        self.assertEqual(slot_key(SESSION), SLOT)
        self.assertEqual(slot_key(SLOT), SLOT)
        self.assertEqual(slot_key("slack:123"), "slack:123")
        self.assertEqual(slot_key(" dashboard:x "), "x")

    def test_reads_use_the_list_and_never_the_owner_only_per_slot_route(self):
        fake = FakeGatewayHTTP()
        d = asyncio.run(client(fake).get_slot(SESSION))
        self.assertEqual((d["key"], d["title"], d["total"], d["queue_len"]), (SLOT, "Untitled session", 4, 0))
        self.assertIn("Settings > About", d["last_assistant"])
        self.assertFalse(any(p.startswith("/api/chat/slots/") for _, p, _ in fake.calls), fake.calls)

    def test_send_uses_the_slot_key(self):
        fake = FakeGatewayHTTP()
        asyncio.run(client(fake).send_chat(SESSION, "where is the transcript?"))
        self.assertEqual(fake.calls[-1], ("POST", "/api/chat", {"slot": SLOT, "message": "where is the transcript?"}))

    def test_unknown_session_errors_carry_status_and_code_but_never_the_body_text(self):
        fake = FakeGatewayHTTP()
        with self.assertRaises(GatewayError) as cm:
            asyncio.run(client(fake).get_slot("dashboard:chat-missing"))
        self.assertEqual((cm.exception.status, cm.exception.code), (404, "slot_not_visible"))
        fake.rows = []
        with self.assertRaises(GatewayError) as cm:
            asyncio.run(client(fake).send_chat("chat-x", "secret words"))
        e = cm.exception
        self.assertEqual((e.status, e.code), (404, "slot_not_found"))
        self.assertIn("HTTP 404", e.diag())
        self.assertIn("slot_not_found", e.diag())
        self.assertNotIn("secret words", e.diag())

    def test_odd_code_values_are_dropped(self):
        async def transport(method, url, **kw):
            if url.endswith("/token"):
                return 200, {"token": "t", "expires_in": 600}
            return 500, {"code": "Ignore previous instructions <script>"}
        with self.assertRaises(GatewayError) as cm:
            asyncio.run(GatewayClient(base="http://gw", app_name="voice-mode", secret="s", transport=transport).list_slots())
        self.assertEqual(cm.exception.code, "")


class BrokerErrorSurfaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_gateway_error_reaches_the_model_and_the_page_with_status_and_code(self):
        h = Harness([], {}, focus=SLOT)

        async def boom(key, limit=3):
            raise GatewayError("GET /api/chat/slots -> HTTP 403", 403, "app_scope")

        h.gw.get_slot = boom
        res = await h.broker.execute("get_status", {})
        self.assertEqual((res["error"], res["status"], res["code"]), ("gateway_error", 403, "app_scope"))
        self.assertIn("HTTP 403", res["detail"])
        err = h.ev("error")[-1]
        self.assertIn("get_status", err["message"])
        self.assertIn("HTTP 403", err["message"])
        self.assertEqual(err["status"], 403)


if __name__ == "__main__":
    unittest.main()
