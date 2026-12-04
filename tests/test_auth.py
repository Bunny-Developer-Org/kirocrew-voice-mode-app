import hashlib
import os
import time
import unittest

from backend import auth

SECRET = "s3cret-for-tests"
NONCE_A = "a" * 32
NONCE_B = "b" * 32
GW = "http://127.0.0.1:8123"


class TicketTests(unittest.TestCase):
    def test_single_use(self):
        s = auth.TicketStore()
        t = s.mint()
        self.assertTrue(s.consume(t))
        self.assertFalse(s.consume(t), "replayed ticket must be refused")

    def test_expired_ticket_refused(self):
        s = auth.TicketStore(ttl=30)
        t = s.mint(now=1000.0)
        self.assertFalse(s.consume(t, now=1031.0))

    def test_ticket_valid_inside_ttl(self):
        s = auth.TicketStore(ttl=30)
        t = s.mint(now=1000.0)
        self.assertTrue(s.consume(t, now=1029.0))

    def test_unknown_and_empty_refused(self):
        s = auth.TicketStore()
        self.assertFalse(s.consume("nope"))
        self.assertFalse(s.consume(""))
        self.assertFalse(s.consume(None))  # type: ignore[arg-type]

    def test_only_digest_is_stored(self):
        s = auth.TicketStore()
        t = s.mint()
        self.assertNotIn(t, s._live)
        self.assertIn(hashlib.sha256(t.encode()).hexdigest(), s._live)

    def test_cap_on_live_tickets(self):
        s = auth.TicketStore(max_live=2)
        self.assertIsNotNone(s.mint())
        self.assertIsNotNone(s.mint())
        self.assertIsNone(s.mint())

    def test_tickets_are_32_random_bytes(self):
        t = auth.TicketStore().mint()
        self.assertGreaterEqual(len(t), 43)  # token_urlsafe(32)


class OriginTests(unittest.TestCase):
    def test_accepts_localhost_form_only(self):
        self.assertTrue(auth.allowed_ws_origin("http://localhost:8123", GW))
        self.assertTrue(auth.allowed_ws_origin("http://localhost:8123", "http://localhost:8123"))

    def test_rejects_everything_else(self):
        for origin in (
            None, "", "null", "http://127.0.0.1:8123", "http://localhost:9999", "https://localhost:8123",
            "http://evil.example:8123", "http://localhost.evil.example:8123", "http://localhost:8123/x",
            "http://user@localhost:8123", "http://localhost", "file://", "http://localhost:8123?x=1",
        ):
            self.assertFalse(auth.allowed_ws_origin(origin, GW), origin)

    def test_bad_gateway_origin_refuses(self):
        for gw in ("", "garbage", "https://127.0.0.1:8123", "http://127.0.0.1"):
            self.assertFalse(auth.allowed_ws_origin("http://localhost:8123", gw), gw)

    def test_subprotocol_ticket(self):
        self.assertEqual(auth.ticket_from_subprotocols("vm.v1, vm-ticket.abc_-123"), "abc_-123")
        self.assertEqual(auth.ticket_from_subprotocols("vm-ticket.abc"), "")  # vm.v1 must be offered
        self.assertEqual(auth.ticket_from_subprotocols(None), "")
        self.assertEqual(auth.ticket_from_subprotocols("vm.v1"), "")


class ProxySignatureTests(unittest.TestCase):
    def sign(self, **kw):
        base = dict(secret=SECRET, ts=int(time.time()), nonce=NONCE_A, method="POST", target="/api/ws-ticket", body=b"")
        base.update(kw)
        return auth.sign_v2(**base)

    def verify(self, header, nonce=NONCE_A, cache=None, **kw):
        base = dict(method="POST", target="/api/ws-ticket", body=b"", cache=cache or auth.ReplayCache(), secret=SECRET)
        base.update(kw)
        return auth.verify_v2(header, nonce, **base)

    def test_valid(self):
        self.assertTrue(self.verify(self.sign()))

    def test_replay_refused(self):
        cache = auth.ReplayCache()
        h = self.sign()
        self.assertTrue(self.verify(h, cache=cache))
        self.assertFalse(self.verify(h, cache=cache))

    def test_wrong_secret_target_method_body_nonce(self):
        h = self.sign()
        self.assertFalse(self.verify(h, secret="other"))
        self.assertFalse(self.verify(h, target="/api/settings"))
        self.assertFalse(self.verify(h, method="GET"))
        self.assertFalse(self.verify(h, body=b"x"))
        self.assertFalse(self.verify(h, nonce=NONCE_B))

    def test_skew_refused(self):
        old = self.sign(ts=int(time.time()) - 120)
        self.assertFalse(self.verify(old))

    def test_malformed_refused(self):
        for h in ("", "x", "12:", ":abc", "²:abc", "9" * 20 + ":a"):
            self.assertFalse(self.verify(h), h)
        self.assertFalse(self.verify(self.sign(), nonce="short"))
        self.assertFalse(self.verify(self.sign(), secret=""))

    def test_non_ascii_signature_does_not_raise(self):
        self.assertFalse(self.verify(f"{int(time.time())}:\ud800é"))


class PrincipalTests(unittest.TestCase):
    def claim(self, kind="owner-session", owner="owner1", **kw):
        return auth.sign_principal(kind=kind, owner_id=owner, method="POST", target="/api/ws-ticket", body=b"", secret=SECRET, **kw)

    def verify(self, header, cache=None, **kw):
        base = dict(method="POST", target="/api/ws-ticket", body=b"", cache=cache or auth.ReplayCache(), secret=SECRET)
        base.update(kw)
        return auth.verify_principal(header, **base)

    def test_owner_claim(self):
        c = self.verify(self.claim())
        self.assertEqual((c.kind, c.owner_id), ("owner-session", "owner1"))

    def test_app_token_claim_has_other_kind(self):
        c = self.verify(self.claim(kind="app-token", owner=""))
        self.assertEqual(c.kind, "app-token")  # main.guard refuses it for owner routes

    def test_owner_kind_requires_owner_id_and_other_kinds_forbid_it(self):
        self.assertIsNone(self.verify(self.claim(kind="owner-session", owner="")))
        self.assertIsNone(self.verify(self.claim(kind="app-token", owner="x")))

    def test_replay_refused(self):
        cache = auth.ReplayCache()
        h = self.claim()
        self.assertIsNotNone(self.verify(h, cache=cache))
        self.assertIsNone(self.verify(h, cache=cache))

    def test_tamper_refused(self):
        h = self.claim()
        enc, _, sig = h.rpartition(".")
        self.assertIsNone(self.verify(enc + "." + "0" * 64))
        self.assertIsNone(self.verify(h, target="/api/other"))
        self.assertIsNone(self.verify(h, secret="other"))
        self.assertIsNone(self.verify("A" + enc[1:] + "." + sig))

    def test_stale_refused(self):
        self.assertIsNone(self.verify(self.claim(now=time.time() - 300)))

    def test_garbage_refused(self):
        for h in ("", "abc", ".", "a.b", "!!!." + "0" * 64, "x" * 5000 + ".y"):
            self.assertIsNone(self.verify(h), h[:20])


class ParityWithPlatformTests(unittest.TestCase):
    """Cross-check against the installed kiro_crew proxy_auth when it is importable."""

    def setUp(self):
        # Importing kiro_crew reads the owner's config (read-only) and prints notices, so it is opt-in.
        if os.environ.get("VOICE_MODE_PARITY") != "1":
            self.skipTest("set VOICE_MODE_PARITY=1 to cross-check against the installed kiro_crew")
        try:
            from kiro_crew.apps import proxy_auth as pa
        except Exception:
            self.skipTest("kiro_crew not importable here")
        self.pa = pa

    def test_v2_matches_platform_signer(self):
        ts = int(time.time())
        theirs = self.pa.sign_proxy_request_v2(secret=SECRET, ts=ts, nonce=NONCE_A, method="PUT", target="/api/x?y=1", body=b"{}")
        ours = auth.sign_v2(secret=SECRET, ts=ts, nonce=NONCE_A, method="PUT", target="/api/x?y=1", body=b"{}")
        self.assertEqual(theirs, ours)

    def test_principal_matches_platform_signer(self):
        rid = "c" * 32
        now = time.time()
        theirs = self.pa.sign_proxy_principal_claim(kind="owner-session", owner_id="o", method="GET", target="/api/s", body=b"",
                                                   secret=SECRET, now=now, request_id=rid)
        ours = auth.sign_principal(kind="owner-session", owner_id="o", method="GET", target="/api/s", body=b"",
                                   secret=SECRET, now=now, request_id=rid)
        self.assertEqual(theirs, ours)
        self.assertIsNotNone(auth.verify_principal(theirs, method="GET", target="/api/s", body=b"", cache=auth.ReplayCache(), secret=SECRET))


if __name__ == "__main__":
    unittest.main()
