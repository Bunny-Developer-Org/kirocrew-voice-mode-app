"""HTTP + WebSocket tests against the real aiohttp app (in-process, loopback, no vendor)."""

import asyncio
import json
import logging
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path

import aiohttp
from aiohttp.test_utils import TestClient, TestServer

from backend import auth, main
from backend.settings import Settings

SECRET = "test-secret-123"
GW = "http://127.0.0.1:8123"
KEY = "AIzaSyTESTKEY0123456789abcdefghij"


def signed(method, target, body=b"", *, kind="owner-session", owner="owner1", nonce=None, secret=SECRET, principal=True):
    ts = int(time.time())
    nonce = nonce or os.urandom(16).hex()
    h = {
        "X-KiroCrew-Proxy-V2": auth.sign_v2(secret=secret, ts=ts, nonce=nonce, method=method, target=target, body=body),
        "X-KiroCrew-Proxy-Nonce": nonce,
    }
    if principal:
        h["X-KiroCrew-Principal"] = auth.sign_principal(kind=kind, owner_id=owner if kind == "owner-session" else "",
                                                       method=method, target=target, body=body, secret=secret)
    return h


class HttpBase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "data")
        self.ctx = main.Ctx(settings=self.settings, secret=SECRET, gateway_origin=GW, port=8123)
        self.client = TestClient(TestServer(main.make_app(self.ctx)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def post_json(self, path, data, **kw):
        body = json.dumps(data).encode()
        return await self.client.put(path, data=body, headers=signed("PUT", path, body, **kw))


class RouteAuthTests(HttpBase):
    async def test_health_is_open_and_leaks_nothing(self):
        r = await self.client.get("/health")
        self.assertEqual(r.status, 200)
        text = await r.text()
        self.assertNotIn(SECRET, text)

    async def test_unsigned_requests_are_401(self):
        for method, path in (("GET", "/api/settings"), ("POST", "/api/ws-ticket"), ("GET", "/api/diag"),
                             ("GET", "/api/status"), ("PUT", "/api/settings/keys"), ("DELETE", "/api/settings/keys/gemini")):
            r = await self.client.request(method, path)
            self.assertEqual(r.status, 401, f"{method} {path}")

    async def test_wrong_secret_is_401(self):
        r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket", secret="other"))
        self.assertEqual(r.status, 401)

    async def test_non_owner_principals_are_403(self):
        for kind in ("app-token", "agent-tool", "none"):
            r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket", kind=kind))
            self.assertEqual(r.status, 403, kind)

    async def test_missing_principal_is_403(self):
        r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket", principal=False))
        self.assertEqual(r.status, 403)

    async def test_signature_is_bound_to_path(self):
        h = signed("GET", "/api/status")
        r = await self.client.get("/api/settings", headers=h)
        self.assertEqual(r.status, 401)

    async def test_replayed_request_is_401(self):
        h = signed("POST", "/api/ws-ticket")
        self.assertEqual((await self.client.post("/api/ws-ticket", headers=h)).status, 200)
        self.assertEqual((await self.client.post("/api/ws-ticket", headers=h)).status, 401)

    async def test_ticket_route_returns_port_and_ticket(self):
        r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket"))
        data = await r.json()
        self.assertEqual(data["port"], 8123)
        self.assertGreaterEqual(len(data["ticket"]), 43)

    async def test_status_route_for_the_chip_with_session_key_query(self):
        t = "/api/status?session_key=dashboard:chat-2-1787502679"
        self.assertEqual((await self.client.get(t)).status, 401)
        r = await self.client.get(t, headers=signed("GET", t, principal=False))
        data = await r.json()
        self.assertEqual((data["state"], data["detail"]), ("warn", "no key"))
        self.assertLessEqual(len(data["tooltip"]), 200)
        self.settings.set_key("gemini", KEY)
        r = await self.client.get(t, headers=signed("GET", t, principal=False))
        data = await r.json()
        self.assertEqual((data["state"], data["detail"], data["voice"]), ("none", "", "idle"))
        self.assertNotIn(KEY, json.dumps(data))

    async def test_status_chip(self):
        r = await self.client.get("/api/status", headers=signed("GET", "/api/status", principal=False))
        self.assertEqual((await r.json())["state"], "warn")
        self.settings.set_key("gemini", KEY)
        r = await self.client.get("/api/status", headers=signed("GET", "/api/status", principal=False))
        self.assertEqual((await r.json())["state"], "none", "idle with a key: the chip keeps its default colour")


class DiagAndSingleSessionTests(HttpBase):
    async def test_diag_reports_principal_kind_for_step_1(self):
        for kind, expect in (("owner-session", "owner-session"), ("app-token", "app-token")):
            h = signed("GET", "/api/diag", kind=kind)
            data = await (await self.client.get("/api/diag", headers=h)).json()
            self.assertEqual(data["principalKind"], expect)
        data = await (await self.client.get("/api/diag", headers=signed("GET", "/api/diag", principal=False))).json()
        self.assertEqual(data["principalKind"], "absent-or-invalid")
        self.assertNotIn(SECRET, json.dumps(data))

    async def test_a_new_page_socket_replaces_the_open_one(self):
        async def ticket():
            r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket"))
            return (await r.json())["ticket"]

        async def connect(t):
            return await self.client.ws_connect("/ws", protocols=("vm.v1", f"vm-ticket.{t}"), headers={"Origin": "http://localhost:8123"})

        first = await connect(await ticket())
        await first.send_str(json.dumps({"t": "start", "provider": "test"}))
        await first.receive()
        first_session = self.ctx.current
        second = await connect(await ticket())  # e.g. Talk in a session while the app page still holds a socket
        msgs = []
        while True:
            m = await first.receive()
            if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                break
            msgs.append(json.loads(m.data))
        self.assertEqual(first.close_code, 4001)
        self.assertIn({"t": "closed", "reason": "replaced"}, msgs)
        self.assertFalse(first_session.active)
        self.assertIsNot(self.ctx.current, first_session)
        await second.send_str(json.dumps({"t": "start", "provider": "test"}))
        self.assertEqual(json.loads((await second.receive()).data)["state"], "listening")
        self.assertTrue(self.ctx.ws_open)
        await second.close()
        for _ in range(50):
            if not self.ctx.ws_open:
                break
            await asyncio.sleep(0.01)
        self.assertFalse(self.ctx.ws_open)

    async def test_simultaneous_page_sockets_leave_one_live_conversation(self):
        async def ticket():
            r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket"))
            return (await r.json())["ticket"]

        async def connect(t):
            return await self.client.ws_connect("/ws", protocols=("vm.v1", f"vm-ticket.{t}"),
                                                headers={"Origin": "http://localhost:8123"})

        tickets = [await ticket() for _ in range(6)]
        clients = await asyncio.gather(*(connect(t) for t in tickets), return_exceptions=True)
        socks = [c for c in clients if not isinstance(c, Exception)]
        self.assertGreaterEqual(len(socks), 2, "the test needs concurrent handshakes to race")

        async def drain(c):
            try:
                while True:
                    m = await asyncio.wait_for(c.receive(), 0.2)
                    if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED):
                        return
            except asyncio.TimeoutError:
                return

        await asyncio.gather(*(drain(c) for c in socks))
        alive = [c for c in socks if not c.closed]
        self.assertLessEqual(len(alive), 1, "only one page socket may survive simultaneous connects")
        self.assertTrue(self.ctx.ws_open)
        self.assertIsNotNone(self.ctx.ws_conn)
        for c in socks:
            await c.close()
        for _ in range(50):
            if not self.ctx.ws_open:
                break
            await asyncio.sleep(0.01)
        self.assertFalse(self.ctx.ws_open)

    async def test_replacement_still_requires_origin_and_ticket(self):
        r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket"))
        t = (await r.json())["ticket"]
        first = await self.client.ws_connect("/ws", protocols=("vm.v1", f"vm-ticket.{t}"), headers={"Origin": "http://localhost:8123"})
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.client.ws_connect("/ws", protocols=("vm.v1", "vm-ticket.forged"), headers={"Origin": "http://localhost:8123"})
        self.assertFalse(first.closed, "a refused newcomer must not close the open conversation")
        await first.close()


class SettingsRouteTests(HttpBase):
    async def test_key_roundtrip_never_returns_the_key(self):
        r = await self.post_json("/api/settings/keys", {"provider": "gemini", "key": KEY})
        self.assertEqual(r.status, 200)
        text = await r.text()
        self.assertNotIn(KEY, text)
        data = json.loads(text)
        self.assertEqual(data["keys"]["gemini"], {"set": True, "last4": KEY[-4:]})
        h = signed("GET", "/api/settings")
        text = await (await self.client.get("/api/settings", headers=h)).text()
        self.assertNotIn(KEY, text)

    async def test_key_file_is_0600_in_masked_dir_and_nothing_else_has_it(self):
        await self.post_json("/api/settings/keys", {"provider": "gemini", "key": KEY})
        root = Path(self.tmp.name) / "data"
        keys = root / "secrets" / "keys.json"
        self.assertEqual(stat.S_IMODE(keys.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(keys.parent.stat().st_mode), 0o700)
        self.assertEqual([p.name for p in keys.parent.iterdir()], ["keys.json"], "no temp files left")
        for p in root.rglob("*"):
            if p.is_file() and p != keys:
                self.assertNotIn(KEY, p.read_text(), p.name)

    async def test_invalid_key_error_does_not_echo_it(self):
        bad = "has space and ünicode " + KEY
        r = await self.post_json("/api/settings/keys", {"provider": "gemini", "key": bad})
        self.assertEqual(r.status, 400)
        self.assertNotIn(KEY, await r.text())

    async def test_key_never_in_logs(self):
        with self.assertLogs("voice-mode", level="DEBUG") as cm, self.assertLogs("aiohttp", level="DEBUG") as cm2:
            logging.getLogger("voice-mode").info("probe")
            logging.getLogger("aiohttp").info("probe")
            await self.post_json("/api/settings/keys", {"provider": "gemini", "key": KEY})
        self.assertNotIn(KEY, "\n".join(cm.output + cm2.output))

    async def test_delete_key(self):
        await self.post_json("/api/settings/keys", {"provider": "grok", "key": "xai-" + "A" * 30})
        r = await self.client.delete("/api/settings/keys/grok", headers=signed("DELETE", "/api/settings/keys/grok"))
        self.assertFalse((await r.json())["keys"]["grok"]["set"])
        r = await self.client.delete("/api/settings/keys/evil", headers=signed("DELETE", "/api/settings/keys/evil"))
        self.assertEqual(r.status, 400)

    async def test_config_validation(self):
        ok = await self.post_json("/api/settings", {"audioOutput": "speakers", "idleMinutes": 5})
        self.assertEqual((await ok.json())["config"]["audioOutput"], "speakers")
        for bad in ({"audioOutput": "radio"}, {"idleMinutes": 0}, {"idleMinutes": "3"}, {"nope": 1}, {"language": "x y"}):
            self.assertEqual((await self.post_json("/api/settings", bad)).status, 400, bad)

    async def test_non_json_body(self):
        body = b"not json"
        r = await self.client.put("/api/settings", data=body, headers=signed("PUT", "/api/settings", body))
        self.assertEqual(r.status, 400)


class WebSocketTests(HttpBase):
    ORIGIN = "http://localhost:8123"

    async def ticket(self):
        r = await self.client.post("/api/ws-ticket", headers=signed("POST", "/api/ws-ticket"))
        return (await r.json())["ticket"]

    async def connect(self, ticket, origin=ORIGIN):
        return await self.client.ws_connect("/ws", protocols=("vm.v1", f"vm-ticket.{ticket}"), headers={"Origin": origin} if origin else {})

    async def test_good_connection_and_test_tone_echo(self):
        ws = await self.connect(await self.ticket())
        self.assertEqual(ws.protocol, "vm.v1")
        await ws.send_str(json.dumps({"t": "start", "provider": "test"}))
        self.assertEqual(json.loads((await ws.receive()).data)["state"], "listening")
        for _ in range(10):
            await ws.send_bytes(b"\x00\x01" * 1600)
        echo = {"t": ""}
        while echo["t"] != "echo":  # chip-state frames may come first
            echo = json.loads((await ws.receive()).data)
        self.assertEqual((echo["t"], echo["bytes"], echo["frames"]), ("echo", 32000, 10))
        await ws.send_str(json.dumps({"t": "tone"}))
        sizes = []
        for _ in range(15):
            m = await ws.receive()
            self.assertEqual(m.type, aiohttp.WSMsgType.BINARY)
            sizes.append(len(m.data))
        self.assertEqual(sizes, [4800] * 15)  # 100 ms of 24 kHz PCM16
        await ws.close()

    async def test_ticket_is_single_use(self):
        t = await self.ticket()
        ws = await self.connect(t)
        await ws.close()
        with self.assertRaises(aiohttp.WSServerHandshakeError) as cm:
            await self.connect(t)
        self.assertEqual(cm.exception.status, 403)

    async def test_bad_origins_refused(self):
        for origin in (None, "http://evil.example:8123", "http://127.0.0.1:8123", "null", "http://localhost:1"):
            with self.assertRaises(aiohttp.WSServerHandshakeError, msg=str(origin)) as cm:
                await self.connect(await self.ticket(), origin=origin)
            self.assertEqual(cm.exception.status, 403)

    async def test_bad_origin_does_not_burn_the_ticket(self):
        t = await self.ticket()
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.connect(t, origin="http://evil.example:8123")
        ws = await self.connect(t)
        await ws.close()

    async def test_missing_or_forged_ticket_refused(self):
        for t in ("", "forged", "A" * 43):
            with self.assertRaises(aiohttp.WSServerHandshakeError):
                await self.connect(t)

    async def test_expired_ticket_refused(self):
        t = await self.ticket()
        self.ctx.tickets._ttl = -1
        # re-mint with the shortened ttl: the stored expiry is already in the past
        t2 = self.ctx.tickets.mint()
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.connect(t2)

    async def test_start_without_key_reports_error_and_keeps_socket(self):
        ws = await self.connect(await self.ticket())
        await ws.send_str(json.dumps({"t": "start", "provider": "gemini"}))
        msg = json.loads((await ws.receive()).data)
        self.assertEqual(msg["t"], "error")
        self.assertNotIn("AIza", msg["message"])
        await ws.close()


if __name__ == "__main__":
    unittest.main()
