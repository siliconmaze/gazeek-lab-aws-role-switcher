"""A console sign-in URL from temporary credentials, through the AWS federation endpoint.

Documented by AWS in "Enable custom identity broker access to the AWS console": send the session (access key,
secret, token) to the federation endpoint's getSigninToken action, get a SigninToken back, and put it in a login
URL. The URL is valid for 15 minutes and opens the console as the role: treat it as a secret.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Callable

from .credentials import Credentials

# AWSR_FEDERATION_ENDPOINT exists for tests against a stub; leave it unset in real use.
FEDERATION_ENDPOINT = os.environ.get("AWSR_FEDERATION_ENDPOINT", "https://signin.aws.amazon.com/federation")
DEFAULT_DESTINATION = "https://console.aws.amazon.com/"
ISSUER = "https://gazeek.com/blog/aws-role-switcher-cli"


def _get(url: str, timeout: float = 10.0) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (fixed https endpoint)
        return r.read().decode("utf-8")


def signin_token_request(creds: Credentials, session_duration: int | None = None, endpoint: str = FEDERATION_ENDPOINT) -> str:
    """The getSigninToken request URL. It carries the secret key, so it is sent, never shown or logged."""
    if not creds.session_token:
        raise ValueError("a console URL needs temporary credentials (with a session token), not long-term access keys")
    session = json.dumps(
        {"sessionId": creds.access_key_id, "sessionKey": creds.secret_access_key, "sessionToken": creds.session_token}
    )
    params = {"Action": "getSigninToken", "Session": session}
    if session_duration:
        # AWS: allowed only for credentials from AssumeRole* without role chaining; 900 to 43200 seconds.
        params["SessionDuration"] = str(int(session_duration))
    return endpoint + "?" + urllib.parse.urlencode(params)


def login_url(signin_token: str, destination: str = DEFAULT_DESTINATION, issuer: str = ISSUER, endpoint: str = FEDERATION_ENDPOINT) -> str:
    params = {"Action": "login", "Issuer": issuer, "Destination": destination, "SigninToken": signin_token}
    return endpoint + "?" + urllib.parse.urlencode(params)


def console_url(
    creds: Credentials,
    *,
    destination: str = DEFAULT_DESTINATION,
    session_duration: int | None = None,
    fetch: Callable[[str], str] = _get,
    endpoint: str = FEDERATION_ENDPOINT,
) -> str:
    """Ask the federation endpoint for a sign-in token and return the console login URL."""
    body = fetch(signin_token_request(creds, session_duration, endpoint))
    try:
        token = json.loads(body)["SigninToken"]
    except (ValueError, KeyError) as exc:
        raise RuntimeError("the federation endpoint gave no SigninToken (were these credentials from AssumeRole?)") from exc
    return login_url(token, destination, endpoint=endpoint)


def region_destination(region: str | None) -> str:
    """The console home page for a Region, or the global one."""
    if not region:
        return DEFAULT_DESTINATION
    return f"https://{region}.console.aws.amazon.com/console/home?region={region}"
