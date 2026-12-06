"""Client log route, lifecycle lines and the node checks for clientlog.mjs."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend import lifecycle
from backend import main as m
from backend.settings import Settings
from tests.test_http import HttpBase, signed

ROOT = Path(__file__).resolve().parent.parent


class ClientLineTests(unittest.TestCase):
    def test_line_is_short_scrubbed_and_drops_unknown_fields(self):
        line = lifecycle.client_line({
            "build": "0.1.0-x", "page": "abc", "module": "session-control", "event": "error",
            "msg": "boom Bearer abcdefghijklmnop\nnext" + "y" * 400, "stack": ["at a", "at b", "at c", "at d"],
            "storeBuild": "none", "keys": ["start", "stop", 5], "transcript": "secret words",
        })
        self.assertTrue(line.startswith("client: build=0.1.0-x page=abc module=session-control event=error storeBuild=none"))
        self.assertNotIn("abcdefghijklmnop", line)
        self.assertNotIn("secret words", line)
        self.assertNotIn("\n", line)
        self.assertNotIn("at d", line)
        self.assertIn("keys=start,stop", line)
        self.assertLess(len(line), 900)

    def test_missing_fields_are_marked(self):
        self.assertEqual(lifecycle.client_line({}), "client: build=? page=? module=? event=? storeBuild=-")

    def test_rate_limit(self):
        t = [0.0]
        rl = lifecycle.RateLimit(n=3, window=60, clock=lambda: t[0])
        self.assertEqual([rl.allow() for _ in range(5)], [True, True, True, False, False])
        self.assertEqual(rl.dropped, 2)
        t[0] = 61
        self.assertTrue(rl.allow())

    def test_identity_names_version_and_build(self):
        ident = lifecycle.identity()
        version = json.loads((ROOT / "app.json").read_text())["version"]
        # a release build (<version>-<date>.<n>) or a dev build between releases (<version>+dev.<date>.<n>)
        self.assertRegex(ident, rf"v={re.escape(version)} build={re.escape(version)}(-|\+dev\.)\d{{8}}\.\d+")


class ClientLogRouteTests(HttpBase):
    async def post(self, body: bytes, sign=True):
        headers = {"Content-Type": "application/json"}
        if sign:
            headers.update(signed("POST", "/api/clientlog", body, principal=False))
        return await self.client.post("/api/clientlog", data=body, headers=headers)

    async def test_signed_post_logs_one_line(self):
        with self.assertLogs("voice-mode", level="INFO") as cm:
            r = await self.post(json.dumps({"build": "b1", "module": "session-control", "event": "load"}).encode())
        self.assertEqual(r.status, 200)
        self.assertTrue(any("client: build=b1" in x and "event=load" in x for x in cm.output))

    async def test_unsigned_post_is_refused(self):
        r = await self.post(b"{}", sign=False)
        self.assertEqual(r.status, 401)

    async def test_oversized_body_is_refused(self):
        r = await self.post(json.dumps({"msg": "x" * 5000}).encode())
        self.assertEqual(r.status, 400)

    async def test_rate_limited(self):
        self.ctx.client_rate = lifecycle.RateLimit(n=2)
        codes = [(await self.post(b'{"event":"e"}')).status for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


class LifecycleHookTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_and_stop_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = m.make_app(m.Ctx(settings=Settings(Path(tmp)), secret="s", gateway_origin="http://127.0.0.1:1", port=1))
            with self.assertLogs("voice-mode", level="INFO") as cm:
                await m._on_startup(app)
                await m._on_shutdown(app)
                app[m.LIFECYCLE_KEY].stop_reason = "signal SIGTERM"
                await m._on_shutdown(app)
        self.assertIn("lifecycle: start pid=", cm.output[0])
        self.assertIn("build=", cm.output[0])
        self.assertIn("reason=unknown", cm.output[1])
        self.assertIn("reason=signal SIGTERM", cm.output[2])

    def test_on_startup_and_on_shutdown_are_registered(self):
        app = m.make_app(m.Ctx(settings=Settings(Path(tempfile.mkdtemp())), secret="s", gateway_origin="http://x", port=1))
        self.assertIn(m._on_startup, app.on_startup)
        self.assertIn(m._on_shutdown, app.on_shutdown)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ClientLogNodeTests(unittest.TestCase):
    def test_clientlog_module(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "clientlog_check.mjs")], capture_output=True, text=True, timeout=30, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("clientlog checks ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
