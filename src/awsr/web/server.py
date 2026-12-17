"""The local web UI: a small server on 127.0.0.1 only, one page, and a JSON API guarded by a per-run token.

Safety rules, each tested:
- binds to 127.0.0.1, never 0.0.0.0;
- every /api call must carry the random token printed at start (X-Awsr-Token header);
- the Host header must be 127.0.0.1:<port> or localhost:<port> (stops DNS rebinding);
- an Origin header, when sent, must be this server's own (stops other sites in your browser);
- POSTs must be application/json (a plain HTML form on another site can't send that without CORS);
- secrets never go into the page: keys are masked, and exports are only returned to the copy button.
Credentials live in this process's memory and in the AWS CLI's own caches, nowhere else.
"""

from __future__ import annotations

import hmac
import json
import secrets
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Callable

from ..core import (
    Credentials,
    Identity,
    NeedsSsoLogin,
    console_url,
    load_profiles,
    region_destination,
    resolve,
    shell_exports,
    whoami,
)

DEFAULT_PORT = 5188


class State:
    def __init__(self, port: int, token: str, *, profiles_loader=load_profiles, resolver=resolve, identify=whoami,
                 make_console_url=console_url, sso_login: Callable[[str], None] | None = None):
        self.port = port
        self.token = token
        self.load = profiles_loader
        self.resolve = resolver
        self.identify = identify
        self.console_url = make_console_url
        self.sso_login = sso_login or (lambda p: subprocess.run(["aws", "sso", "login", "--profile", p], check=True, stdout=sys.stderr))
        self.lock = threading.Lock()
        self.creds: Credentials | None = None
        self.identity: Identity | None = None
        self.env: str | None = None

    @property
    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    @property
    def allowed_origins(self) -> set[str]:
        return {f"http://{h}" for h in self.allowed_hosts}

    def status(self) -> dict:
        if not self.creds:
            return {"active": False}
        return {
            "active": True,
            "profile": self.creds.profile,
            "env": self.env,
            "account": self.identity.account if self.identity else None,
            "arn": self.identity.arn if self.identity else None,
            "principal": self.identity.principal if self.identity else None,
            "maskedKey": self.creds.masked_key,
            "expiration": self.creds.expiration.isoformat() if self.creds.expiration else None,
            "secondsLeft": self.creds.seconds_left(),
            "region": self.creds.region,
        }


def make_handler(state: State):
    page = resources.files("awsr.web").joinpath("page.html").read_text("utf-8")

    class Handler(BaseHTTPRequestHandler):
        server_version = "awsr"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet, and never log query strings
            pass

        # ---- helpers ----
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in state.allowed_hosts

        def _api_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is not None and origin not in state.allowed_origins:
                return False
            sent = self.headers.get("X-Awsr-Token", "")
            return hmac.compare_digest(sent.encode(), state.token.encode())

        def _body(self) -> dict:
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                raise ValueError("Content-Type must be application/json")
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10_000:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        # ---- routes ----
        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            path = self.path.split("?", 1)[0]
            if path == "/":
                return self._send(200, page.encode(), "text/html; charset=utf-8")
            if not path.startswith("/api/"):
                return self._json(404, {"error": "not found"})
            if not self._api_ok():
                return self._json(403, {"error": "forbidden"})
            if path == "/api/profiles":
                return self._json(200, {"profiles": [p.to_dict() for p in state.load()]})
            if path == "/api/status":
                with state.lock:
                    return self._json(200, state.status())
            return self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            if not self._api_ok():
                return self._json(403, {"error": "forbidden"})
            try:
                body = self._body()
            except ValueError as exc:
                return self._json(415, {"error": str(exc)})
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/assume":
                    return self._assume(body)
                if path == "/api/sso-login":
                    name = body.get("profile", "")
                    if name not in {p.name for p in state.load()}:
                        return self._json(404, {"error": "no such profile"})
                    state.sso_login(name)
                    return self._json(200, {"ok": True})
                if path == "/api/console":
                    with state.lock:
                        creds = state.creds
                    if not creds:
                        return self._json(409, {"error": "assume a role first"})
                    url = state.console_url(creds, destination=region_destination(creds.region))
                    return self._json(200, {"url": url})
                if path == "/api/exports":
                    with state.lock:
                        creds, env = state.creds, state.env
                    if not creds:
                        return self._json(409, {"error": "assume a role first"})
                    return self._json(200, {"exports": shell_exports(creds, env)})
                if path == "/api/clear":
                    with state.lock:
                        state.creds = state.identity = state.env = None
                    return self._json(200, {"active": False})
            except Exception as exc:  # reported to the page, never a stack trace
                return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
            return self._json(404, {"error": "not found"})

        def _assume(self, body: dict):
            name = body.get("profile", "")
            profile = next((p for p in state.load() if p.name == name), None)
            if profile is None:
                return self._json(404, {"error": "no such profile"})
            code = str(body.get("mfaCode") or "").strip()
            if profile.mfa_serial and not code:
                return self._json(428, {"error": "mfa", "needsMfa": True, "mfaSerial": profile.mfa_serial})
            try:
                creds = state.resolve(name, mfa_code=(lambda _prompt: code) if code else None)
            except NeedsSsoLogin:
                return self._json(401, {"error": "sso", "needsSsoLogin": True})
            ident = state.identify(creds)
            with state.lock:
                state.creds, state.identity, state.env = creds, ident, profile.env
                return self._json(200, state.status())

    return Handler


def make_server(port: int = DEFAULT_PORT, token: str | None = None, **state_kwargs) -> tuple[ThreadingHTTPServer, State]:
    token = token or secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", port), None)  # type: ignore[arg-type]
    real_port = server.server_address[1]
    state = State(real_port, token, **state_kwargs)
    server.RequestHandlerClass = make_handler(state)
    return server, state


def serve(port: int = DEFAULT_PORT, open_browser: bool = True) -> None:
    server, state = make_server(port)
    url = f"http://127.0.0.1:{state.port}/#t={state.token}"
    print(f"awsr web UI: {url}", file=sys.stderr)
    print("Only this machine can reach it. Ctrl+C stops it and forgets the role.", file=sys.stderr)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print(f"stopped at {datetime.now(timezone.utc):%H:%M:%S} UTC", file=sys.stderr)
