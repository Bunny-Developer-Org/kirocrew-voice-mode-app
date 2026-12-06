import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
M = json.loads((ROOT / "app.json").read_text())


class ManifestStaticTests(unittest.TestCase):
    def test_security_fields(self):
        self.assertEqual(M["credentialMasks"], ["secrets/"])
        self.assertIs(M["backend"]["signedPrincipal"], True)
        self.assertEqual(M["backend"]["port"], "auto")
        self.assertIs(M["defaultEnabled"], False)

    def test_permissions_are_the_planned_ones(self):
        p = M["permissions"]
        self.assertEqual(set(p), {"api", "events", "sessionApproval", "network", "storage"})
        self.assertNotIn("agentTurns", p)
        self.assertEqual(set(p["api"]), {"/apps/voice-mode/api", "/apps/voice-mode/api/*", "/api/chat", "/api/chat/slots", "/api/chat/slots/*"})

    def test_referenced_files_exist(self):
        self.assertTrue((ROOT / M["backend"]["entryPoint"]).is_file())
        self.assertTrue((ROOT / "ui" / M["ui"]["entry"]).is_file())
        for c in M["contributes"]["sessionControls"]:
            self.assertTrue((ROOT / "ui" / c["entryPoint"]).is_file())
        for tab in M["contributes"]["panelTabs"]:
            self.assertTrue((ROOT / "ui" / tab["entry"]).is_file(), tab["id"])
        for f in ("capture-worklet.js", "playback-worklet.js", "voice-client.mjs", "voice-store.mjs", "voice-ui.mjs", "panel.mjs"):
            self.assertTrue((ROOT / "ui" / "dist" / f).is_file(), f)

    def test_ui_imports_only_host_modules_and_siblings(self):
        for f in (ROOT / "ui" / "dist").glob("*.mjs"):
            for spec in re.findall(r"^import .* from '([^']+)'", f.read_text(), re.M):
                # Host modules only (the import map serves one shared instance of each); shipped Meetings lists the same set.
                self.assertTrue(spec in ("react", "@kirocrew/app-sdk", "@kirocrew/app-sdk/ui", "@tanstack/react-query")
                                or spec.startswith("./"), f"{f.name}: {spec}")

    def test_ui_tree_holds_no_secrets_and_no_vendor_urls(self):
        # ui/ is served unauthenticated and same-origin, and the CSP blocks vendor sockets anyway.
        for f in (ROOT / "ui").rglob("*"):
            if f.is_file():
                text = f.read_text()
                self.assertNotRegex(text, r"AIza[0-9A-Za-z_\-]{20,}|xai-[0-9A-Za-z]{16,}")
                self.assertNotIn("wss://", text)
                self.assertNotIn("api.x.ai", text)

    def test_page_code_never_calls_chat_routes_directly(self):
        # permissions.api also scopes the page client; only the backend may reach /api/chat (click gate).
        for f in (ROOT / "ui").rglob("*"):
            if f.is_file():
                self.assertNotIn("/api/chat", f.read_text(), f.name)

    def test_page_releases_the_mic_when_the_backend_closes_the_session(self):
        src = (ROOT / "ui" / "dist" / "voice-client.mjs").read_text()
        self.assertRegex(src, r"msg\.t === 'closed'\) \{ this\.stopMic\(\)")

    def test_confirm_button_is_delayed_and_not_cleared_optimistically(self):
        src = (ROOT / "ui" / "dist" / "voice-ui.mjs").read_text()
        self.assertIn("CONFIRM_DELAY_MS = 1500", src)
        self.assertIn("disabled: !armed", src)
        self.assertIn("store.confirm(ev.nativeEvent)", src)
        self.assertNotRegex(src, r"confirm\([^)]*\)\)\s*(dispatch|store\.set)")
        self.assertIn("keyTail", src)
        self.assertIn("targetPendingApproval", src)

    def test_all_three_surfaces_share_one_store_and_one_ui(self):
        for name in ("panel.mjs", "index.mjs"):
            self.assertIn("voice-ui.mjs", (ROOT / "ui" / "dist" / name).read_text(), name)
        self.assertIn("voice-store.mjs", (ROOT / "ui" / "dist" / "session-control.mjs").read_text())
        self.assertNotIn("new VoiceClient", (ROOT / "ui" / "dist" / "index.mjs").read_text())
        self.assertEqual((ROOT / "ui" / "dist" / "voice-ui.mjs").read_text().count("new VoiceClient"), 0)
        self.assertEqual((ROOT / "ui" / "dist" / "voice-store.mjs").read_text().count("new VoiceClient"), 1)

    def test_chip_reads_the_session_from_the_host_props_and_toggles_without_a_popover(self):
        src = (ROOT / "ui" / "dist" / "session-control.mjs").read_text()
        self.assertIn("props.session", src)  # host renders the module with { session: { sessionKey }, onClose }
        self.assertIn("onClose()", src)
        self.assertIn("return null", src, "the module renders nothing")
        self.assertIn("store.stop('stopped')", src)
        self.assertIn("store.startFromChip(", src)
        self.assertNotIn("VoiceControls", src, "no popover UI any more")
        store = (ROOT / "ui" / "dist" / "voice-store.mjs").read_text()
        self.assertIn("['session-control-status']", store)
        self.assertIn("invalidateQueries", store)

    def test_panel_tab_gets_its_session_from_app_info(self):
        src = (ROOT / "ui" / "dist" / "panel.mjs").read_text()
        self.assertIn("useAppInfo", src)
        self.assertIn("info.session.sessionKey", src)
        self.assertNotIn("autoStart", src)

    def test_a_page_conversation_yields_to_a_session_chip_and_start_is_never_silent(self):
        src = (ROOT / "ui" / "dist" / "voice-store.mjs").read_text()
        self.assertIn("if (isActive() && key !== state.sessionKey) stop('session changed')", src)
        self.assertIn("Voice is already running", src)
        self.assertIn("placeOf(window.location)", src)

    def test_store_releases_the_mic_on_every_exit_path(self):
        src = (ROOT / "ui" / "dist" / "voice-store.mjs").read_text()
        for needle in ("e.t === 'closed' || e.t === 'socket_closed'", "pagehide", "stop('navigated away')",
                       "'session changed'", "c.close()", "clearInterval(navTimer)"):
            self.assertIn(needle, src, needle)

    def test_panel_tab_declaration_matches_platform_rules(self):
        for tab in M["contributes"]["panelTabs"]:
            self.assertEqual(len(M["contributes"]["panelTabs"]), 1)
            for field in ("id", "title", "menuLabel", "entry"):  # the host ignores a tab missing any of these
                self.assertTrue(tab.get(field), field)

    def test_relay_lines_and_confirm_setting_in_the_ui(self):
        store = (ROOT / "ui" / "dist" / "voice-store.mjs").read_text()
        ui = (ROOT / "ui" / "dist" / "voice-ui.mjs").read_text()
        page = (ROOT / "ui" / "dist" / "settings.mjs").read_text()
        self.assertIn("case 'relayed'", store)
        self.assertIn("Sent to session: ", ui)
        self.assertIn("Your words, to: ", ui)
        self.assertIn("confirmBeforeSending", page)

    def test_settings_page_has_allow_other_sessions_default_off_and_tab_param(self):
        src = (ROOT / "ui" / "dist" / "settings.mjs").read_text()
        self.assertIn("allowOtherSessions", src)
        # Settings is the default tab; ?tab=test opens the test page (behaviour checked in tests/onboarding_check.mjs)
        self.assertIn("initialTab(window.location.search)", (ROOT / "ui" / "dist" / "index.mjs").read_text())

    def test_confirm_requires_a_trusted_click(self):
        src = (ROOT / "ui" / "dist" / "voice-client.mjs").read_text()
        self.assertIn("event.isTrusted !== true", src)


class ManifestPlatformTests(unittest.TestCase):
    def test_validates_with_installed_platform(self):
        if os.environ.get("VOICE_MODE_PARITY") != "1":
            self.skipTest("set VOICE_MODE_PARITY=1 to validate against the installed kiro_crew")
        try:
            from kiro_crew.apps.manifest import AppManifest
        except Exception:
            self.skipTest("kiro_crew not importable here")
        errors = AppManifest.from_dict(M).validate(ROOT)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()


class ProxyMappingTests(unittest.IsolatedAsyncioTestCase):
    """The manifest/page URLs must resolve to registered backend routes under the REAL mapping rules.

    Rules, read from the installed KiroCrew 0.15.0rc2:
      * dashboard chip: GET /apps/<app>/api/<statusPath>?session_key=...   (static/dist first-load-shared: appSessionStatus, processBacked)
      * gateway proxy:  /apps/<name>/api/<path>  ->  backend  /api/<path>   (apps/routes_proxy.py:286,385)
      * statusPath must match ^[a-z0-9][a-z0-9/_-]{0,63}$                    (apps/manifest_contributes.py:38)
    """

    STATUS_RE = re.compile(r"^[a-z0-9][a-z0-9/_-]{0,63}$")
    PROXY_PREFIX = "/apps/voice-mode/api/"

    @staticmethod
    def proxied_backend_path(public_path: str) -> str:
        assert public_path.startswith(ProxyMappingTests.PROXY_PREFIX), public_path
        return "/api/" + public_path[len(ProxyMappingTests.PROXY_PREFIX):]

    async def resolve(self, method: str, backend_path: str):
        from aiohttp.test_utils import make_mocked_request
        from backend import main

        app = main.make_app(main.Ctx(secret="s", gateway_origin="http://127.0.0.1:1", port=1))
        info = await app.router.resolve(make_mocked_request(method, backend_path, app=app))
        return info.http_exception is None

    async def test_status_path_resolves_to_a_registered_signed_route(self):
        for ctl in M["contributes"]["sessionControls"]:
            sp = ctl["statusPath"]
            self.assertRegex(sp, self.STATUS_RE)
            public = self.PROXY_PREFIX + sp + "?session_key=abc"
            backend = self.proxied_backend_path(public.split("?")[0])
            self.assertTrue(await self.resolve("GET", backend), f"{public} -> {backend} is not a backend route")
            self.assertNotIn("api/", sp, "statusPath is relative to /apps/<app>/api/; a leading api/ doubles the prefix")

    async def test_old_double_api_value_would_have_404ed(self):
        backend = self.proxied_backend_path(self.PROXY_PREFIX + "api/status")
        self.assertEqual(backend, "/api/api/status")
        self.assertFalse(await self.resolve("GET", backend))

    async def test_every_page_fetch_maps_to_a_registered_route(self):
        found = set()
        for f in (ROOT / "ui" / "dist").glob("*.mjs"):
            found |= set(re.findall(r"\$\{(?:BASE|apiBase)\}(/[A-Za-z0-9/_-]*)", f.read_text()))
        self.assertTrue({"/ws-ticket", "/settings", "/settings/keys", "/diag"} <= {p.rstrip("/") for p in found}, found)
        for tail in sorted(found):
            tail = tail + "x" if tail.endswith("/") else tail  # template literal segment such as /settings/keys/${provider}
            backend = self.proxied_backend_path(self.PROXY_PREFIX + tail.lstrip("/"))
            ok = [m for m in ("GET", "POST", "PUT", "DELETE") if await self.resolve(m, backend)]
            self.assertTrue(ok, f"page fetch {tail} -> {backend} has no backend route")

    async def test_status_route_stays_signed_and_uses_the_raw_target_with_query(self):
        # The gateway signs /api/<path>?<query>; the chip adds ?session_key=. guard() verifies request.raw_path (path + query).
        import os, time, tempfile
        from pathlib import Path
        from aiohttp.test_utils import TestClient, TestServer
        from backend import auth, main
        from backend.settings import Settings

        with tempfile.TemporaryDirectory() as tmp:
            ctx = main.Ctx(settings=Settings(Path(tmp)), secret="s3", gateway_origin="http://127.0.0.1:8123", port=8123)
            async with TestClient(TestServer(main.make_app(ctx))) as c:
                target = "/api/status?session_key=abc%20d"
                self.assertEqual((await c.get(target)).status, 401, "unsigned must be refused")
                nonce = os.urandom(16).hex()
                h = {"X-KiroCrew-Proxy-V2": auth.sign_v2(secret="s3", ts=int(time.time()), nonce=nonce, method="GET", target=target, body=b""),
                     "X-KiroCrew-Proxy-Nonce": nonce}
                r = await c.get(target, headers=h)
                self.assertEqual(r.status, 200)
                self.assertIn((await r.json())["state"], ("ok", "warn"))


class IconTests(unittest.TestCase):
    """Library tile art comes from manifest `iconPath` (extra field), served at /apps/<name>/art/<path>.

    Rules read from the installed 0.15.0rc2: routes_art.py (declared path only, extension allowlist, regular file,
    <= 8 MiB, no `..`/leading slash), registry_pipeline/store_art.py:262,267; shipped apps use assets/icon.png, 256-512 px PNG.
    """

    ALLOWED = {".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
    MAX_BYTES = 8 * 1024 * 1024

    def test_icon_path_is_declared_and_follows_the_serving_rules(self):
        rel = M.get("iconPath")
        self.assertIsInstance(rel, str)
        self.assertTrue(rel and ".." not in rel and not rel.startswith("/"))
        f = ROOT / rel
        self.assertIn(f.suffix.lower(), self.ALLOWED)
        self.assertTrue(f.is_file() and not f.is_symlink())
        self.assertLessEqual(f.stat().st_size, self.MAX_BYTES)

    def test_icon_is_a_square_png_like_the_shipped_apps(self):
        import struct
        data = (ROOT / M["iconPath"]).read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", data[16:24])
        self.assertEqual(w, h)
        self.assertGreaterEqual(w, 256)

    def test_sidebar_page_icon_is_a_name_the_host_maps(self):
        # first-load bundle maps these lucide names for pages (AudioLines, Mic among them)
        for page in M["ui"]["pages"]:
            self.assertIn(page["icon"], {"AudioLines", "Mic", "Package", "Shield", "Bot", "Search", "Tag", "Users", "Zap", "Star", "Cat"})

    def test_svg_source_has_no_script(self):
        svg = (ROOT / "assets" / "icon.svg").read_text()
        self.assertNotRegex(svg.lower(), r"<script|onload=|href=")
