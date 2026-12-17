"""The portal API, against moto's fake STS. The federation endpoint is stubbed: no request leaves the machine."""

import functools
import json
import urllib.parse

import boto3
import pytest
from moto import mock_aws

import handler
from awsr.core import console as core_console

TRUST = json.dumps(
    {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::123456789012:root"}, "Action": "sts:AssumeRole"}]}
)


def event(route, groups="[developers]", username="alice@example.com", body=None):
    c = {"username": username, "client_id": "abc", "token_use": "access"}
    if groups is not None:
        c["cognito:groups"] = groups
    return {"routeKey": route, "requestContext": {"authorizer": {"jwt": {"claims": c}}}, "body": json.dumps(body) if body is not None else None}


def call(*a, **kw):
    r = handler.handler(event(*a, **kw))
    return r["statusCode"], json.loads(r["body"])


@pytest.fixture
def aws(monkeypatch):
    with mock_aws():
        iam = boto3.client("iam", region_name="eu-west-2")
        for name in ("gazeek-dev-role-switcher-demo-readonly", "gazeek-dev-role-switcher-demo-dev"):
            iam.create_role(RoleName=name, AssumeRolePolicyDocument=TRUST, MaxSessionDuration=3600)
        handler._sts = None
        sent = []
        handler.sts().meta.events.register("provide-client-params.sts.AssumeRole", lambda params, **_: sent.append(dict(params)))
        yield sent
        handler._sts = None


@pytest.fixture
def federation(monkeypatch):
    seen = []

    def fake(url):
        seen.append(url)
        return json.dumps({"SigninToken": "TOKEN123"})

    monkeypatch.setattr(handler, "console_url", functools.partial(core_console.console_url, fetch=fake))
    return seen


# ---------------------------------------------------------------- claims


@pytest.mark.parametrize(
    "raw, want",
    [
        ("[readonly developers]", {"readonly", "developers"}),  # how an HTTP API passes an array claim to Lambda
        (["readonly", "developers"], {"readonly", "developers"}),
        ('["readonly","developers"]', {"readonly", "developers"}),
        ("developers", {"developers"}),
        (None, set()),
    ],
)
def test_groups_claim_in_every_shape(raw, want):
    assert handler.groups_of({"cognito:groups": raw} if raw is not None else {}) == want


def test_session_name_is_safe_for_sts():
    assert handler.session_name("alice@example.com") == "alice@example.com"
    assert handler.session_name("bob smith/ops") == "bob-smith-ops"
    assert handler.session_name("x") == "user-x"
    assert len(handler.session_name("a" * 100)) == 64


# ---------------------------------------------------------------- routes


def test_me():
    code, body = call("GET /me", groups="[readonly]")
    assert code == 200
    assert body == {"username": "alice@example.com", "groups": ["readonly"], "sessionName": "alice@example.com"}


def test_roles_follow_groups():
    _, dev = call("GET /roles", groups="[developers]")
    _, ro = call("GET /roles", groups="[readonly]")
    _, none = call("GET /roles", groups=None)
    assert [r["id"] for r in dev["roles"]] == ["demo-readonly", "demo-dev"]
    assert [r["id"] for r in ro["roles"]] == ["demo-readonly"]
    assert none["roles"] == []
    assert "groups" not in dev["roles"][0]  # the mapping stays on the server
    assert dev["roles"][0]["arn"] == "arn:aws:iam::123456789012:role/gazeek-dev-role-switcher-demo-readonly"


def test_assume_sets_session_name_source_identity_and_short_duration(aws):
    code, body = call("POST /assume", body={"roleId": "demo-dev"})
    assert code == 200, body
    assert body["assumedRoleArn"].endswith(":assumed-role/gazeek-dev-role-switcher-demo-dev/alice@example.com")
    assert body["credentials"]["accessKeyId"].startswith("ASIA")
    assert body["sourceIdentity"] == "alice@example.com"
    assert "export AWS_SESSION_TOKEN=" in body["exports"] and "export AWSR_ENV=dev" in body["exports"]
    assert body["expiration"].endswith("Z")
    (p,) = aws
    assert p["RoleArn"].endswith("role/gazeek-dev-role-switcher-demo-dev")
    assert p["RoleSessionName"] == "alice@example.com"
    assert p["SourceIdentity"] == "alice@example.com"
    assert p["DurationSeconds"] == 900
    assert p["Tags"] == [{"Key": "via", "Value": "role-switcher-portal"}]


@pytest.mark.parametrize("asked, got", [(60, 900), (1800, 1800), (43200, 3600), ("lots", 900)])
def test_duration_is_clamped_to_role_chaining_limit(aws, asked, got):
    code, _ = call("POST /assume", body={"roleId": "demo-readonly", "durationSeconds": asked})
    assert code == 200
    assert aws[-1]["DurationSeconds"] == got


def test_cannot_assume_a_role_your_groups_do_not_allow(aws):
    code, body = call("POST /assume", groups="[readonly]", body={"roleId": "demo-dev"})
    assert code == 403 and aws == []
    code, _ = call("POST /assume", body={"roleId": "arn:aws:iam::123456789012:role/Admin"})
    assert code == 403 and aws == []


def test_console_link_is_built_server_side(aws, federation):
    code, body = call("POST /console", body={"roleId": "demo-readonly"})
    assert code == 200, body
    assert body["validForSeconds"] == 900
    url = urllib.parse.urlparse(body["url"])
    q = urllib.parse.parse_qs(url.query)
    assert url.netloc == "signin.aws.amazon.com" and q["Action"] == ["login"] and q["SigninToken"] == ["TOKEN123"]
    assert q["Destination"] == ["https://eu-west-2.console.aws.amazon.com/console/home?region=eu-west-2"]
    # The getSigninToken request carried the session and no SessionDuration (not allowed with role chaining).
    (req,) = federation
    sent = urllib.parse.parse_qs(urllib.parse.urlparse(req).query)
    assert sent["Action"] == ["getSigninToken"] and "SessionDuration" not in sent
    assert set(json.loads(sent["Session"][0])) == {"sessionId", "sessionKey", "sessionToken"}
    assert aws[0]["DurationSeconds"] == 900


def test_console_denied_for_other_roles(aws, federation):
    code, _ = call("POST /console", groups="[readonly]", body={"roleId": "demo-dev"})
    assert code == 403 and federation == [] and aws == []


def test_federation_without_token_is_a_502(aws, monkeypatch):
    monkeypatch.setattr(handler, "console_url", functools.partial(core_console.console_url, fetch=lambda u: "{}"))
    code, body = call("POST /console", body={"roleId": "demo-readonly"})
    assert code == 502 and "token" in body["error"]


def test_id_tokens_are_refused():
    e = event("GET /roles")
    e["requestContext"]["authorizer"]["jwt"]["claims"]["token_use"] = "id"
    assert handler.handler(e)["statusCode"] == 401


def test_no_user_no_answer():
    assert handler.handler({"routeKey": "GET /roles", "requestContext": {}})["statusCode"] == 401


def test_unknown_route():
    code, _ = call("DELETE /roles")
    assert code == 404


def test_responses_are_never_cached(aws):
    r = handler.handler(event("POST /assume", body={"roleId": "demo-readonly"}))
    assert r["headers"]["cache-control"] == "no-store"
