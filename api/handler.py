"""The role switcher portal's API: one Lambda function behind an API Gateway HTTP API.

API Gateway has already checked the caller's Amazon Cognito access token (a JWT authorizer) before this code runs,
so every request here comes from a signed-in user. The function reads who they are and which Cognito groups they
are in from the token's claims, and only ever assumes a role that one of those groups is allowed.

Routes:
  GET  /me       who you are, as the portal sees you
  GET  /roles    the roles your groups allow
  POST /assume   {"roleId": "...", "durationSeconds": 900}: temporary credentials for one role
  POST /console  {"roleId": "..."}: a one-time AWS console sign-in link for that role

The console link and the shell exports reuse the part 3 tool's core (awsr.core), copied into the function's package
at build time, unchanged. Nothing here stores anything: there is no database and no secret.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import timezone
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

from awsr.core.console import console_url, region_destination
from awsr.core.credentials import Credentials
from awsr.core.exports import shell_exports

log = logging.getLogger()
log.setLevel(logging.INFO)

ROLES_FILE = Path(os.environ.get("ROLES_FILE", Path(__file__).with_name("roles.json")))
MIN_SECONDS = 900  # STS minimum
MAX_SECONDS = 3600  # role chaining: the Lambda's own role assumes the target, so AWS caps the session at one hour
DEFAULT_SECONDS = int(os.environ.get("DEFAULT_SESSION_SECONDS", "900"))
SESSION_TAG = {"Key": "via", "Value": "role-switcher-portal"}

_sts = None


def sts():
    global _sts
    if _sts is None:
        region = os.environ.get("AWS_REGION", "eu-west-2")
        _sts = boto3.client("sts", region_name=region, endpoint_url=f"https://sts.{region}.amazonaws.com")
    return _sts


# ---------------------------------------------------------------- config


def load_roles() -> list[dict]:
    """roles.json, with {account_id} filled from the ACCOUNT_ID variable Terraform sets, so no account id is in git."""
    raw = ROLES_FILE.read_text().replace("{account_id}", os.environ.get("ACCOUNT_ID", "111122223333"))
    return json.loads(raw)["roles"]


# ---------------------------------------------------------------- who is calling


def claims(event: dict) -> dict:
    return event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {}) or {}


def groups_of(c: dict) -> set[str]:
    """cognito:groups, however it arrives. An HTTP API hands a Lambda array claims as one string, "[a b]"."""
    g = c.get("cognito:groups")
    if g is None:
        return set()
    if isinstance(g, list):
        return {str(x) for x in g}
    return {x for x in re.split(r"[\s,\[\]\"]+", str(g)) if x}


def username_of(c: dict) -> str:
    return str(c.get("username") or c.get("cognito:username") or "")


def session_name(username: str) -> str:
    """RoleSessionName allows letters, digits and =,.@_- and 2 to 64 characters. It shows in CloudTrail and the ARN."""
    name = re.sub(r"[^\w+=,.@-]", "-", username)[:64]
    return name if len(name) >= 2 else f"user-{name}"


def allowed_roles(c: dict) -> list[dict]:
    mine = groups_of(c)
    return [r for r in load_roles() if mine & set(r.get("groups", []))]


def public_role(r: dict) -> dict:
    return {k: r[k] for k in ("id", "label", "env", "account", "arn", "description") if k in r}


# ---------------------------------------------------------------- AWS calls


def assume(role: dict, username: str, seconds: int) -> tuple[Credentials, str]:
    r = sts().assume_role(
        RoleArn=role["arn"],
        RoleSessionName=session_name(username),
        SourceIdentity=session_name(username),  # follows this person through any role they chain to, into CloudTrail
        DurationSeconds=seconds,
        Tags=[SESSION_TAG],
    )
    c = r["Credentials"]
    exp = c["Expiration"]
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    creds = Credentials(c["AccessKeyId"], c["SecretAccessKey"], c["SessionToken"], exp, profile=role["id"], region=role.get("region"))
    return creds, r["AssumedRoleUser"]["Arn"]


# ---------------------------------------------------------------- HTTP


def respond(status: int, body: Any) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def body_of(event: dict) -> dict:
    try:
        b = json.loads(event.get("body") or "{}")
        return b if isinstance(b, dict) else {}
    except ValueError:
        return {}


def pick_role(c: dict, role_id: Any) -> dict | None:
    return next((r for r in allowed_roles(c) if r["id"] == role_id), None)


def handler(event: dict, context: Any = None) -> dict:
    route = event.get("routeKey", "")
    c = claims(event)
    # Only access tokens: an ID token for the same app client would also pass the JWT authorizer (its aud is the
    # client id), but it is meant for the page, not for calling APIs.
    if c.get("token_use") != "access":
        return respond(401, {"error": "send the access token, not the ID token"})
    user = username_of(c)
    if not user:
        return respond(401, {"error": "no user in the token"})

    if route == "GET /me":
        return respond(200, {"username": user, "groups": sorted(groups_of(c)), "sessionName": session_name(user)})

    if route == "GET /roles":
        return respond(200, {"roles": [public_role(r) for r in allowed_roles(c)]})

    if route in ("POST /assume", "POST /console"):
        b = body_of(event)
        role = pick_role(c, b.get("roleId"))
        if role is None:
            # The same answer for "no such role" and "not yours": it tells a caller nothing about other roles.
            log.info(json.dumps({"event": "denied", "user": user, "roleId": str(b.get("roleId"))[:64]}))
            return respond(403, {"error": "that role is not one of yours"})
        try:
            if route == "POST /assume":
                seconds = b.get("durationSeconds", DEFAULT_SECONDS)
                seconds = max(MIN_SECONDS, min(MAX_SECONDS, int(seconds) if str(seconds).isdigit() else DEFAULT_SECONDS))
                creds, arn = assume(role, user, seconds)
                log.info(json.dumps({"event": "assume", "user": user, "role": role["arn"], "seconds": seconds}))
                return respond(
                    200,
                    {
                        "role": public_role(role),
                        "assumedRoleArn": arn,
                        "sourceIdentity": session_name(user),
                        "expiration": creds.expiration.isoformat().replace("+00:00", "Z"),
                        "credentials": {
                            "accessKeyId": creds.access_key_id,
                            "secretAccessKey": creds.secret_access_key,
                            "sessionToken": creds.session_token,
                        },
                        "exports": shell_exports(creds, role.get("env")),
                    },
                )
            # POST /console: a fresh short session, made here, so the browser never sends keys back to us.
            creds, _ = assume(role, user, MIN_SECONDS)
            url = console_url(creds, destination=region_destination(role.get("region")))
            log.info(json.dumps({"event": "console", "user": user, "role": role["arn"]}))
            return respond(200, {"url": url, "validForSeconds": 900})
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "Error")
            log.warning(json.dumps({"event": "sts-error", "user": user, "role": role["arn"], "code": code}))
            return respond(502, {"error": f"AWS STS said {code}"})
        except RuntimeError as exc:
            log.warning(json.dumps({"event": "federation-error", "user": user, "error": str(exc)}))
            return respond(502, {"error": "the AWS sign-in endpoint gave no token"})

    return respond(404, {"error": "no such route"})
