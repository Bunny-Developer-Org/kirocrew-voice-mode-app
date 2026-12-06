"""Log redaction and the diagnostics bundle, on the REAL backend modules (redaction, diagnostics, main route, a real
voice session flow). Negative controls: fake keys (shaped and unshaped), a fake home path, a fake transcript, a
session title, an e-mail, a bearer token, a ticket and a LAN IP must be absent from the file log and the bundle."""

import asyncio
import io
import logging
import tempfile
import unittest
from pathlib import Path

from backend import diagnostics, redaction
from backend.settings import Settings
from tests import test_relay as tr
from tests.fakes import FakeGateway, slot
from tests.test_http import HttpBase, signed

SHAPED_KEY = "AIzaSyFAKEKEY0123456789abcdefghijkl"
PLAIN_KEY = "plainsecretvalue7781"  # no known shape: only the known-value pass can catch it
HOME = "/Users/janedoe/projects/voice"
TRANSCRIPT = "please read my private diary entry about Zanzibar"
TITLE = "Secret Project Phoenix"
LEAKS = (SHAPED_KEY, PLAIN_KEY, "janedoe", "Zanzibar", "Phoenix", "jane@example.com", "abcdef0123456789abcdef0123456789",
         "eyJhbGciOiJIUzI1NiJ9", "192.168.1.237", "tok_live_ABCDEFG123")


class Capture:
    """Root logging through redaction.install() into a buffer, as main() does into stderr."""

    def __init__(self, redact):
        self.buf = io.StringIO()
        self.root = logging.getLogger()
        self.saved = (list(self.root.handlers), self.root.level)
        redaction.install(redact, stream=self.buf)

    def close(self):
        for h in list(self.root.handlers):
            self.root.removeHandler(h)
        for h in self.saved[0]:
            self.root.addHandler(h)
        self.root.setLevel(self.saved[1])
        logging.captureWarnings(False)
        return self.buf.getvalue()


class RedactorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Settings(Path(self.tmp.name))
        self.s.set_key("gemini", SHAPED_KEY)
        self.s.set_key("grok", PLAIN_KEY)
        self.r = redaction.Redactor(redaction.default_secrets(self.s))

    def tearDown(self):
        self.tmp.cleanup()

    def test_secrets_paths_and_personal_data_are_removed(self):
        line = (f"boom key {SHAPED_KEY} other {PLAIN_KEY} in {HOME}/x.py from jane@example.com "
                "Authorization: Bearer tok_live_ABCDEFG123 ticket=abcdef0123456789abcdef0123456789 "
                "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlZm9v peer 192.168.1.237")
        out = self.r(line)
        for leak in LEAKS:
            self.assertNotIn(leak, out, leak)
        self.assertIn("~/projects/voice/x.py", out)

    def test_troubleshooting_value_is_kept(self):
        keep = ("voice start failed: provider=gemini focused=True: ConnectionClosedError 1008 API key not valid "
                "HTTP 404 slot_not_found chip status read: asked=...96379468 -> listening ttfa 812 ms "
                "client: build=0.1.2-20261206.1 page=k3j9x0aa module=session-control event=start ws://127.0.0.1:52811/ws")
        self.assertEqual(self.r(keep), keep)

    def test_known_secret_with_no_shape_is_caught_after_it_is_saved(self):
        r = redaction.Redactor(redaction.default_secrets(self.s), ttl=0)
        self.s.set_key("grok", "zzzz" + "notashape4419")
        self.assertNotIn("notashape4419", r("x zzzznotashape4419 y"))

    def test_formatter_redacts_tracebacks_and_warnings(self):
        cap = Capture(self.r)
        try:
            try:
                raise ValueError(f"bad file {HOME}/a.json key={PLAIN_KEY}")
            except ValueError:
                logging.getLogger("voice-mode").exception("crash")
            import warnings
            warnings.warn(f"odd path {HOME}")
        finally:
            out = cap.close()
        self.assertIn("Traceback", out)
        self.assertIn("ValueError", out)
        for leak in ("janedoe", PLAIN_KEY):
            self.assertNotIn(leak, out)

    def test_stderr_stream_wrapper(self):
        buf = io.StringIO()
        w = redaction.RedactingStream(buf, self.r)
        w.write(f"raw print {SHAPED_KEY}\npartial {HOME}")
        w.flush()
        self.assertNotIn(SHAPED_KEY, buf.getvalue())
        self.assertNotIn("janedoe", buf.getvalue())


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Settings(Path(self.tmp.name))
        self.s.set_key("gemini", SHAPED_KEY)
        self.s.set_key("grok", PLAIN_KEY)
        self.s.update_config({"outputDeviceId": "a1b2c3d4"})
        logs = Path(self.tmp.name) / "logs"
        logs.mkdir()
        # an OLD, unredacted backend.log (written before 0.1.2 or by the gateway)
        (logs / "backend.log").write_text("\n".join([
            f"2026-12-06 10:00:00 voice-mode INFO lifecycle: start pid=1 v=0.1.1 build=x",
            f"Traceback (most recent call last):\n  File \"{HOME}/backend/main.py\", line 3",
            f"ERROR key {SHAPED_KEY} and {PLAIN_KEY} from jane@example.com at 192.168.1.237",
            *[f"line {i}" for i in range(400)],
        ]) + "\n")
        self.r = redaction.Redactor(redaction.default_secrets(self.s))

    def tearDown(self):
        self.tmp.cleanup()

    def test_bundle_is_redacted_and_useful(self):
        b = diagnostics.bundle(self.s, self.r)
        t = b["text"]
        for leak in LEAKS + ("a1b2c3d4", "last4"):
            self.assertNotIn(leak, t, leak)
        for need in ("app: voice-mode v=", "kirocrew: ", "os: ", "provider: gemini", "keys set: gemini=yes, grok=yes",
                     "outputDevice=chosen device", "--- notable lines", "lifecycle: start", "line 399", "never paste API keys"):
            self.assertIn(need, t, need)
        self.assertNotIn("line 99\n", t, "only the last 300 lines")
        self.assertTrue(b["logPath"].endswith("logs/backend.log"))
        self.assertEqual(b["newIssueUrl"], diagnostics.NEW_ISSUE_URL)

    def test_missing_log_file(self):
        (Path(self.tmp.name) / "logs" / "backend.log").unlink()
        self.assertIn("--- last 0 lines", diagnostics.bundle(self.s, self.r)["text"])

    def test_short_path(self):
        self.assertEqual(diagnostics.short_path("/Users/janedoe/.kiro/crew/x.log"), "~/.kiro/crew/x.log")


class DiagnosticsRouteTests(HttpBase):
    async def test_owner_only_and_redacted(self):
        self.settings.set_key("gemini", SHAPED_KEY)
        r = await self.client.get("/api/diagnostics", headers=signed("GET", "/api/diagnostics"))
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")
        body = await r.json()
        self.assertNotIn(SHAPED_KEY, body["text"])
        r = await self.client.get("/api/diagnostics", headers=signed("GET", "/api/diagnostics", principal=False))
        self.assertEqual(r.status, 403)
        r = await self.client.get("/api/diagnostics")
        self.assertEqual(r.status, 401)


class ClientLogRedactionTests(HttpBase):
    async def test_page_error_with_path_key_and_email_is_redacted_in_the_log(self):
        import json
        self.settings.set_key("grok", PLAIN_KEY)
        body = json.dumps({"build": "b", "module": "session-control", "event": "error",
                           "msg": f"failed at file://{HOME}/x.mjs key {PLAIN_KEY} jane@example.com",
                           "stack": [f"at f ({HOME}/y.mjs:1:2)"]}).encode()
        cap = Capture(self.ctx.redact)
        try:
            r = await self.client.post("/api/clientlog", data=body,
                                       headers={"Content-Type": "application/json", **signed("POST", "/api/clientlog", body, principal=False)})
        finally:
            out = cap.close()
        self.assertEqual(r.status, 200)
        self.assertIn("client: build=b", out)
        for leak in ("janedoe", PLAIN_KEY, "jane@example.com"):
            self.assertNotIn(leak, out, leak)


class SessionLogTests(unittest.IsolatedAsyncioTestCase):
    """A real relay flow with a transcript and a titled session: neither reaches the log."""

    asyncSetUp = tr.SessionIntegrationTests.asyncSetUp
    asyncTearDown = tr.SessionIntegrationTests.asyncTearDown
    tick = tr.SessionIntegrationTests.tick
    start = tr.SessionIntegrationTests.start
    user_says = tr.SessionIntegrationTests.user_says

    async def test_transcript_and_title_never_logged(self):
        self.gw.slots = [slot(tr.FOCUS, TITLE, last=3)]
        cap = Capture(redaction.Redactor(redaction.default_secrets(self.settings)))
        try:
            await self.start()
            self.st.states = [{"running": True}, {"running": False, "total": 7, "last_assistant": f"{TITLE} done {TRANSCRIPT}"}]
            await self.user_says(TRANSCRIPT)
            await asyncio.sleep(0.05)
            await self.s.stop("stopped")
        finally:
            out = cap.close()
        self.assertIn("relay sent: turn=1", out, "the flow really ran and logged")
        for leak in ("Zanzibar", "Phoenix", tr.KEY):
            self.assertNotIn(leak, out, leak)


class BugReportNodeTests(unittest.TestCase):
    def test_real_settings_bug_report_helpers(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("node not installed")
        root = Path(__file__).resolve().parent.parent
        r = subprocess.run(["node", "--no-deprecation", "--import", str(root / "tests" / "node_stubs" / "register.mjs"),
                            str(root / "tests" / "bugreport_check.mjs")], capture_output=True, text=True, timeout=60, cwd=root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("bugreport checks ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
