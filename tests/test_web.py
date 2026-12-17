import http.client
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from awsr.core.credentials import Credentials, Identity, NeedsSsoLogin
from awsr.web.server import make_server

SECRET = "wJalrSECRETSECRETSECRET"


@pytest.fixture
def web():
    sso_logins = []
    state_box = {"sso_ok": False}

    def resolver(name, mfa_code=None):
        if name == "dev-admin" and not state_box["sso_ok"]:
            raise NeedsSsoLogin(name)
        if name == "mfa-admin":
            assert mfa_code and mfa_code("prompt") == "123456"
        return Credentials("ASIAFAKEFAKE00001234", SECRET, "TOKEN", datetime.now(timezone.utc) + timedelta(hours=1), name, "eu-west-2")

    def sso_login(name):
        sso_logins.append(name)
        state_box["sso_ok"] = True

    server, state = make_server(
        0,
        token="test-token",
        resolver=resolver,
        identify=lambda c: Identity("123456789012", f"arn:aws:sts::123456789012:assumed-role/{c.profile}/me", "AROA:me"),
        make_console_url=lambda c, destination: "https://signin.aws.amazon.com/federation?Action=login&SigninToken=X",
        sso_login=sso_login,
    )
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield state, sso_logins
    server.shutdown()
    server.server_close()


def call(state, method, path, body=None, token="test-token", host=None, origin=None, ctype="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", state.port, timeout=5)
    headers = {"Host": host or f"127.0.0.1:{state.port}"}
    if token is not None:
        headers["X-Awsr-Token"] = token
    if origin:
        headers["Origin"] = origin
    data = None
    if body is not None:
        data = json.dumps(body)
        headers["Content-Type"] = ctype
    conn.request(method, path, body=data, headers=headers)
    r = conn.getresponse()
    raw = r.read().decode()
    try:
        return r.status, json.loads(raw), r
    except ValueError:
        return r.status, raw, r


def test_binds_to_loopback_only(web):
    state, _ = web
    assert state.port > 0
    # make_server binds 127.0.0.1; the State knows only loopback hosts
    assert state.allowed_hosts == {f"127.0.0.1:{state.port}", f"localhost:{state.port}"}


def test_page_is_served_without_secrets_and_with_strict_headers(web):
    state, _ = web
    code, html, r = call(state, "GET", "/", token=None)
    assert code == 200 and "awsr" in html
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    assert r.getheader("Cache-Control") == "no-store"


def test_api_needs_the_token(web):
    state, _ = web
    assert call(state, "GET", "/api/profiles", token=None)[0] == 403
    assert call(state, "GET", "/api/profiles", token="wrong")[0] == 403
    assert call(state, "GET", "/api/profiles")[0] == 200


def test_dns_rebinding_host_is_refused(web):
    state, _ = web
    assert call(state, "GET", "/api/profiles", host=f"evil.example:{state.port}")[0] == 403
    assert call(state, "GET", "/", host="attacker.test")[0] == 403


def test_other_origins_are_refused(web):
    state, _ = web
    assert call(state, "POST", "/api/assume", {"profile": "team-admin"}, origin="https://evil.example")[0] == 403
    assert call(state, "POST", "/api/assume", {"profile": "team-admin"}, origin=f"http://127.0.0.1:{state.port}")[0] == 200


def test_form_posts_are_refused(web):
    state, _ = web
    assert call(state, "POST", "/api/assume", {"profile": "team-admin"}, ctype="text/plain")[0] == 415


def test_assume_status_never_contains_the_secret(web):
    state, _ = web
    code, body, _ = call(state, "POST", "/api/assume", {"profile": "team-admin"})
    assert code == 200 and body["principal"] == "team-admin/me" and body["maskedKey"] == "ASIA****1234"
    code, status, _ = call(state, "GET", "/api/status")
    assert SECRET not in json.dumps(status) and "TOKEN" not in json.dumps(status)
    assert 3500 < status["secondsLeft"] <= 3600


def test_exports_only_through_the_copy_endpoint(web):
    state, _ = web
    assert call(state, "POST", "/api/exports", {})[0] == 409
    call(state, "POST", "/api/assume", {"profile": "team-admin"})
    code, body, _ = call(state, "POST", "/api/exports", {})
    assert code == 200 and f"export AWS_SECRET_ACCESS_KEY={SECRET}" in body["exports"]


def test_sso_expired_then_login_then_assume(web):
    state, logins = web
    code, body, _ = call(state, "POST", "/api/assume", {"profile": "dev-admin"})
    assert code == 401 and body["needsSsoLogin"]
    assert call(state, "POST", "/api/sso-login", {"profile": "dev-admin"})[0] == 200
    assert logins == ["dev-admin"]
    assert call(state, "POST", "/api/assume", {"profile": "dev-admin"})[0] == 200


def test_sso_login_only_for_known_profiles(web):
    state, logins = web
    assert call(state, "POST", "/api/sso-login", {"profile": "--help; rm -rf /"})[0] == 404
    assert logins == []


def test_mfa_profile_asks_for_a_code(web):
    state, _ = web
    code, body, _ = call(state, "POST", "/api/assume", {"profile": "mfa-admin"})
    assert code == 428 and body["needsMfa"]
    assert call(state, "POST", "/api/assume", {"profile": "mfa-admin", "mfaCode": "123456"})[0] == 200


def test_console_link_and_clear(web):
    state, _ = web
    assert call(state, "POST", "/api/console", {})[0] == 409
    call(state, "POST", "/api/assume", {"profile": "team-admin"})
    code, body, _ = call(state, "POST", "/api/console", {})
    assert code == 200 and body["url"].startswith("https://signin.aws.amazon.com/federation")
    assert call(state, "POST", "/api/clear", {})[1] == {"active": False}
