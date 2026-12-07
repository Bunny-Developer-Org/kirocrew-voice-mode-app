"""Voice Mode backend: aiohttp, own process, loopback only.

Routes
  GET  /health                       unauthenticated (the gateway's own probe), no secrets
  GET  /api/diag                     signed; plan step 1 probes (imports, TLS reach, token exchange)
  POST /api/ws-ticket                signed + owner-session; mints a single-use WS ticket
  GET  /api/settings                 signed + owner-session
  PUT  /api/settings                 signed + owner-session; non-secret config patch
  PUT  /api/settings/keys            signed + owner-session; write-only keys
  DELETE /api/settings/keys/{p}      signed + owner-session
  GET  /api/status                   signed; session-control chip state
  POST /api/clientlog                signed; page diagnostics line into backend.log (capped, rate-limited)
  GET  /api/diagnostics              signed + owner-session; redacted bug-report bundle and the log file path
  GET  /ws                           loopback WebSocket: Origin + ticket (no proxy signature possible)

Run by the gateway: ``python backend/main.py`` with env PORT, KIROCREW_PROXY_SECRET,
KIROCREW_GATEWAY_ORIGIN, KIROCREW_HOME (names confirmed in apps/backend.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import sys
from typing import Any

if __package__ in (None, ""):  # started as ``python backend/main.py``
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    # Before any other backend import: a module compiled below can emit a warning that names its full path.
    from backend import redaction as _early_redaction

    _early_redaction.bootstrap()

from aiohttp import WSMsgType, web

from backend import auth
from backend import diagnostics, lifecycle, redaction
from backend.gateway import GatewayClient, slot_key
from backend.providers.base import Provider, websockets_connector
from backend.providers.gemini import GeminiProvider
from backend.providers.grok import GrokProvider
from backend.providers.openai import OpenAIProvider
from backend.settings import APP_NAME, Settings, SettingsError
from backend.voice_session import VoiceSession

log = logging.getLogger("voice-mode")

CTX_KEY: "web.AppKey[Ctx]" = web.AppKey("ctx", object)
MAX_BODY = 64 * 1024
REPLACED_CLOSE_CODE = 4001
WS_MAX_MSG = 64 * 1024
VENDOR_HOSTS = ("generativelanguage.googleapis.com", "api.x.ai", "api.openai.com")


def build_provider(name: str, *, api_key: str, instructions_for: Any, tools: list[dict[str, Any]],
                   language: str, voice: str, transcription_languages: list[str] | None = None) -> Provider:
    if name == "gemini":
        return GeminiProvider(api_key=api_key, connector=websockets_connector, instructions_for=instructions_for,
                              tools=tools, language=language, voice=voice,
                              transcription_languages=transcription_languages)
    if name == "openai":
        return OpenAIProvider(api_key=api_key, connector=websockets_connector, instructions_for=instructions_for,
                              tools=tools, language=language, voice=voice,
                              transcription_languages=transcription_languages)
    return GrokProvider(api_key=api_key, connector=websockets_connector, instructions_for=instructions_for,
                        tools=tools, language=language, voice=voice)


async def aiohttp_transport(method: str, url: str, *, headers: dict[str, str] | None = None,
                            params: dict[str, Any] | None = None, json: Any = None) -> tuple[int, Any]:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=20)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.request(method, url, headers=headers, params=params, json=json) as r:
                if "text/event-stream" in r.headers.get("Content-Type", ""):
                    # Never read a stream to its end: POST /api/chat without ?ws=1 streams the whole turn
                    # (dashboard/chat_api/chat_send.py, the SSE branch at the end of the handler).
                    return r.status, {"stream": True}
                try:
                    data = await r.json(content_type=None)
                except Exception:
                    data = None
                return r.status, data
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        from backend.gateway import GatewayError

        raise GatewayError(f"{method} {url.split('?')[0].split('//', 1)[-1].split('/', 1)[-1][:60]} -> "
                           f"{type(exc).__name__}", 0, "transport") from None


class Ctx:
    def __init__(self, *, settings: Settings | None = None, secret: str | None = None,
                 gateway_origin: str | None = None, port: int | None = None,
                 provider_factory: Any = build_provider, transport: Any = aiohttp_transport) -> None:
        self.settings = settings or Settings()
        self.secret = os.environ.get("KIROCREW_PROXY_SECRET", "") if secret is None else secret
        self.gateway_origin = os.environ.get("KIROCREW_GATEWAY_ORIGIN", "") if gateway_origin is None else gateway_origin
        self.port = int(os.environ.get("PORT", "0")) if port is None else port
        self.provider_factory = provider_factory
        self.transport = transport
        self.tickets = auth.TicketStore()
        self.client_rate = lifecycle.RateLimit()
        self.redact = redaction.Redactor(redaction.default_secrets(self.settings))
        self.ws_open = False  # one page socket (one vendor session) per backend
        self.ws_conn: web.WebSocketResponse | None = None
        self.ws_lock = asyncio.Lock()  # serialize the claim so two simultaneous connects cannot both open
        self.last_status_log: tuple[str, str, str] | None = None
        self.current: VoiceSession | None = None  # the open page socket's conversation, for the chip status
        self.last_session: VoiceSession | None = None  # kept after close so a failure stays visible on the chip
        self.v2_cache = auth.ReplayCache()
        self.principal_cache = auth.ReplayCache()
        self.gateway = GatewayClient(base=self.gateway_origin or "http://127.0.0.1:0", app_name=APP_NAME,
                                     secret=self.secret, transport=transport)


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status)


def _deny(status: int, code: str) -> web.HTTPException:
    cls = {401: web.HTTPUnauthorized, 403: web.HTTPForbidden, 400: web.HTTPBadRequest, 409: web.HTTPConflict}[status]
    return cls(text=json.dumps({"code": code}), content_type="application/json")


async def guard(request: web.Request, ctx: Ctx, *, owner: bool) -> tuple[bytes, auth.Claim | None]:
    """Verify the gateway proxy signature (and the owner principal when ``owner``)."""
    body = await request.read()
    target = request.raw_path
    ok = auth.verify_v2(
        request.headers.get("X-KiroCrew-Proxy-V2", ""), request.headers.get("X-KiroCrew-Proxy-Nonce", ""),
        method=request.method, target=target, body=body, cache=ctx.v2_cache, secret=ctx.secret)
    if not ok:
        raise _deny(401, "proxy_signature_invalid")
    claim = None
    if owner:
        claim = auth.verify_principal(
            request.headers.get("X-KiroCrew-Principal", ""), method=request.method, target=target,
            body=body, cache=ctx.principal_cache, secret=ctx.secret)
        if claim is None or claim.kind != auth.PRINCIPAL_OWNER_SESSION:
            raise _deny(403, "owner_session_required")
    return body, claim


def _body_json(body: bytes) -> dict[str, Any]:
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        raise _deny(400, "invalid_json") from None
    if not isinstance(data, dict):
        raise _deny(400, "invalid_json")
    return data


# -- routes ----------------------------------------------------------------------------
async def health(request: web.Request) -> web.Response:
    return _json({"status": "ok", "app": APP_NAME})


async def _tls_probe(host: str) -> dict[str, Any]:
    try:
        _r, w = await asyncio.wait_for(asyncio.open_connection(host, 443, ssl=ssl.create_default_context()), 8)
        w.close()
        return {"host": host, "ok": True}
    except Exception as exc:
        return {"host": host, "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}


async def diag(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    raw, _ = await guard(request, ctx, owner=False)
    # S10: tell step 1 which principal kind the page's scoped client reaches the proxy as. Owner routes need "owner-session".
    claim = auth.verify_principal(
        request.headers.get("X-KiroCrew-Principal", ""), method=request.method, target=request.raw_path,
        body=raw, cache=ctx.principal_cache, secret=ctx.secret)
    imports = {}
    for mod in ("aiohttp", "websockets", "kiro_crew"):
        try:
            __import__(mod)
            imports[mod] = True
        except Exception:
            imports[mod] = False
    env_names = ["PORT", "KIROCREW_APP_NAME", "KIROCREW_HOME", "KIROCREW_GATEWAY_ORIGIN",
                 "KIROCREW_GATEWAY_ORIGIN_PROOF", "KIROCREW_PROXY_SECRET"]
    token: dict[str, Any]
    try:
        await ctx.gateway._ensure_token(force=True)
        token = {"ok": True}
    except Exception as exc:
        token = {"ok": False, "error": str(exc)[:160]}
    tls = await asyncio.gather(*(_tls_probe(h) for h in VENDOR_HOSTS))
    return _json({"port": ctx.port, "principalKind": claim.kind if claim else "absent-or-invalid",
                  "envPresent": {n: bool(os.environ.get(n)) for n in env_names},
                  "imports": imports, "tls": tls, "tokenExchange": token,
                  "keysFileMode": oct(ctx.settings.keys_file_mode() or 0)})


async def ws_ticket(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    await guard(request, ctx, owner=True)
    ticket = ctx.tickets.mint()
    if ticket is None:
        return _json({"code": "too_many_tickets"}, 429)
    return _json({"port": ctx.port, "ticket": ticket})


def _settings_view(ctx: Ctx) -> dict[str, Any]:
    return {"config": ctx.settings.get_config(), "keys": ctx.settings.public_view(),
            "minutesToday": round(ctx.settings.minutes_today(), 2)}


async def get_settings(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    await guard(request, ctx, owner=True)
    return _json(_settings_view(ctx))


async def put_settings(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    body, _ = await guard(request, ctx, owner=True)
    try:
        ctx.settings.update_config(_body_json(body))
    except SettingsError as exc:
        return _json({"code": "invalid_setting", "error": str(exc)}, 400)
    return _json(_settings_view(ctx))


async def put_key(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    body, _ = await guard(request, ctx, owner=True)
    data = _body_json(body)
    try:
        ctx.settings.set_key(str(data.get("provider", "")), data.get("key"))
    except SettingsError as exc:
        return _json({"code": "invalid_key", "error": str(exc)}, 400)
    return _json(_settings_view(ctx))  # public view only: {set, last4}


async def delete_key(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    await guard(request, ctx, owner=True)
    try:
        ctx.settings.delete_key(request.match_info["provider"])
    except SettingsError as exc:
        return _json({"code": "invalid_provider", "error": str(exc)}, 400)
    return _json(_settings_view(ctx))


async def usage_route(request: web.Request) -> web.Response:
    """Per provider/model usage with a read-time cost ESTIMATE (owner only)."""
    import datetime as _dt

    from backend import usage as _usage

    ctx: Ctx = request.app[CTX_KEY]
    await guard(request, ctx, owner=True)
    out = _usage.summary(ctx.settings.usage_data(), _dt.date.today())
    out["geminiTier"] = ctx.settings.get_config().get("geminiTier", "free")
    return _json(out)


async def status(request: web.Request) -> web.Response:
    ctx: Ctx = request.app[CTX_KEY]
    await guard(request, ctx, owner=False)
    cfg = ctx.settings.get_config()
    has_key = ctx.settings.public_view().get(cfg["provider"], {}).get("set", False)
    # The dashboard chip polls this with ?session_key=dashboard:<slot> and maps state ok -> green, warn -> amber,
    # none -> default (static/dist main chunk, session-control chip `RZ`); `detail` (<= 40 chars) is the chip text.
    asked = slot_key(request.query.get("session_key", ""))
    sess = ctx.current or ctx.last_session
    focus = sess.broker.focus_key if sess is not None and sess.broker is not None else getattr(sess, "focus", "")
    view = sess.chip_status() if sess is not None and asked and focus == asked else None
    voice = view["voice"] if view else ("nokey" if not has_key else "idle")
    sig = (asked, focus, voice)
    if sig != ctx.last_status_log:  # one line per change, so a chip that never updates can be traced
        ctx.last_status_log = sig
        log.info("chip status read: asked=...%s focus=...%s -> %s", asked[-8:], (focus or "")[-8:], voice)
    if view is not None and not (view["voice"] == "idle" and not has_key):
        return _json(view)
    if not has_key:
        return _json({"state": "warn", "tooltip": "Voice: no API key set. Click Talk to open the Voice settings.",
                      "detail": "no key", "voice": "nokey"})
    return _json({"state": "none", "tooltip": "Talk: click to start a voice conversation with this session.",
                  "detail": "", "voice": "idle"})


class _WsPage:
    def __init__(self, ws: web.WebSocketResponse) -> None:
        self._ws = ws

    async def send_json(self, obj: dict[str, Any]) -> None:
        if not self._ws.closed:
            await self._ws.send_str(json.dumps(obj))

    async def send_bytes(self, data: bytes) -> None:
        if not self._ws.closed:
            await self._ws.send_bytes(data)


async def ws_endpoint(request: web.Request) -> web.StreamResponse:
    ctx: Ctx = request.app[CTX_KEY]
    if not auth.allowed_ws_origin(request.headers.get("Origin"), ctx.gateway_origin):
        log.info("ws refused: origin not allowed")
        raise _deny(403, "origin_not_allowed")
    ticket = auth.ticket_from_subprotocols(request.headers.get("Sec-WebSocket-Protocol"))
    if not ctx.tickets.consume(ticket):
        log.info("ws refused: ticket invalid or expired")
        raise _deny(403, "ticket_invalid")
    # One owner page socket at a time. The lock makes the check + prepare + claim atomic, so two simultaneous
    # connects cannot both pass the ws_open check and open two vendor conversations.
    async with ctx.ws_lock:
        if ctx.ws_open and ctx.ws_conn is not None:
            # One conversation per backend, and the NEWEST owner-authenticated socket wins: a page left open (an app
            # page, another tab, a socket the browser has not closed yet) must not block Talk in a session.
            log.info("ws: replacing the open conversation with a new one")
            old, old_session = ctx.ws_conn, ctx.current
            if old_session is not None:
                await old_session.stop("replaced")
            await old.close(code=REPLACED_CLOSE_CODE, message=b"replaced by a newer Voice window")
            for _ in range(40):  # the old handler's finally clears the slot
                if not ctx.ws_open:
                    break
                await asyncio.sleep(0.05)
        ws = web.WebSocketResponse(protocols=("vm.v1",), max_msg_size=WS_MAX_MSG, heartbeat=20)
        await ws.prepare(request)
        ctx.ws_open = True
        ctx.ws_conn = ws
    log.info("ws accepted")
    session = VoiceSession(page=_WsPage(ws), settings=ctx.settings, gateway=ctx.gateway,
                           provider_factory=ctx.provider_factory)
    ctx.current = ctx.last_session = session
    try:
        async for msg in ws:
            if msg.type == WSMsgType.BINARY:
                await session.handle_audio(msg.data)
            elif msg.type == WSMsgType.TEXT:
                try:
                    obj = json.loads(msg.data)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    await session.handle_text(obj)
            elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                break
    finally:
        if ctx.ws_conn is ws:
            ctx.ws_open = False
            ctx.ws_conn = None
        await session.close()
        if ctx.current is session:
            ctx.current = None
        log.info("ws closed")
    return ws


async def clientlog(request: web.Request) -> web.Response:
    """Page diagnostics: one capped, scrubbed line per event, rate-limited. Signed like every page route."""
    ctx: Ctx = request.app[CTX_KEY]
    if request.content_length is not None and request.content_length > lifecycle.CLIENT_MAX_BODY:
        raise _deny(400, "too_large")
    body, _ = await guard(request, ctx, owner=False)
    if len(body) > lifecycle.CLIENT_MAX_BODY:
        raise _deny(400, "too_large")
    data = _body_json(body)
    if not ctx.client_rate.allow():
        return _json({"ok": False, "dropped": ctx.client_rate.dropped}, status=429)
    log.info("%s", lifecycle.client_line(data))
    return _json({"ok": True})


async def diagnostics_route(request: web.Request) -> web.Response:
    """Owner-only: the redacted bundle the Settings page copies or downloads, plus where backend.log lives."""
    ctx: Ctx = request.app[CTX_KEY]
    await guard(request, ctx, owner=True)
    data = await asyncio.to_thread(diagnostics.bundle, ctx.settings, ctx.redact)
    return web.json_response(data, headers={"Cache-Control": "no-store"})


async def _on_startup(app: web.Application) -> None:
    log.info("lifecycle: start pid=%s %s", os.getpid(), lifecycle.identity())


async def _on_shutdown(app: web.Application) -> None:
    reason = app[LIFECYCLE_KEY].stop_reason or "unknown (no host enable/disable hook; disable, update and restart all stop by signal)"
    log.info("lifecycle: stop pid=%s reason=%s %s", os.getpid(), reason, lifecycle.identity())


class Lifecycle:
    """Mutable holder set before start: aiohttp deprecates changing app state after the app started."""

    def __init__(self) -> None:
        self.stop_reason = ""


LIFECYCLE_KEY: "web.AppKey[Lifecycle]" = web.AppKey("lifecycle", Lifecycle)


def make_app(ctx: Ctx | None = None) -> web.Application:
    app = web.Application(client_max_size=MAX_BODY)
    app[CTX_KEY] = ctx or Ctx()
    app[LIFECYCLE_KEY] = Lifecycle()
    app.add_routes([
        web.get("/health", health),
        web.get("/api/diag", diag),
        web.post("/api/ws-ticket", ws_ticket),
        web.get("/api/settings", get_settings),
        web.put("/api/settings", put_settings),
        web.put("/api/settings/keys", put_key),
        web.delete("/api/settings/keys/{provider}", delete_key),
        web.get("/api/status", status),
        web.get("/api/usage", usage_route),
        web.post("/api/clientlog", clientlog),
        web.get("/api/diagnostics", diagnostics_route),
        web.get("/ws", ws_endpoint),
    ])
    app.on_startup.append(_on_startup)
    app.on_shutdown.append(_on_shutdown)
    return app


def _install_signal_logging(app: web.Application) -> None:
    """Name the signal in the stop line, then stop the way aiohttp's own handler does (GracefulExit)."""
    import signal

    def handler(signame: str) -> None:
        app[LIFECYCLE_KEY].stop_reason = f"signal {signame}"
        raise web.GracefulExit()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, handler, sig.name)
        except (NotImplementedError, RuntimeError):  # Windows / no running loop: aiohttp default handling stays
            pass


def _install_crash_logging() -> None:
    import atexit

    prev = sys.excepthook

    def hook(tp, val, tb):  # an uncaught exception: one line before the default traceback
        log.error("lifecycle: crash pid=%s %s: %s %s", os.getpid(), tp.__name__, str(val)[:200], lifecycle.identity())
        prev(tp, val, tb)

    sys.excepthook = hook
    atexit.register(lambda: log.info("lifecycle: exit pid=%s %s", os.getpid(), lifecycle.identity()))


def main() -> None:
    # Every line that reaches backend.log (this process's stderr) goes through the redactor.
    redaction.install(redaction.Redactor(redaction.default_secrets(Settings())))
    ctx = Ctx()
    if not ctx.port or not ctx.secret:
        log.error("PORT or KIROCREW_PROXY_SECRET missing; refusing to start")
        sys.exit(2)
    _install_crash_logging()
    app = make_app(ctx)

    async def _signals(app: web.Application) -> None:
        _install_signal_logging(app)

    app.on_startup.append(_signals)
    # Loopback only; access log off (no request line is worth logging here). Our own signal handlers replace
    # aiohttp's so the stop line can name the signal.
    web.run_app(app, host="127.0.0.1", port=ctx.port, access_log=None, print=None, handle_signals=False)


if __name__ == "__main__":
    main()
