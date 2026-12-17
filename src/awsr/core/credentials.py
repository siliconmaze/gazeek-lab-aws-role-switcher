"""Get temporary credentials for a profile, and ask STS who they belong to.

The work is done by botocore's own credential providers (assume role, IAM Identity Center, credential_process,
MFA), configured with the same cache folder the AWS CLI uses (~/.aws/cli/cache). So a role assumed here is reused
by `aws --profile <name>` and the other way round, and nothing new is written to disk.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

import boto3
import botocore.session
from botocore.credentials import JSONFileCache
from botocore.exceptions import SSOError, TokenRetrievalError

CLI_CACHE_DIR = os.path.join("~", ".aws", "cli", "cache")


class NeedsSsoLogin(Exception):
    """The IAM Identity Center sign-in for this profile has expired, or never happened."""

    def __init__(self, profile: str, cause: Exception | None = None):
        super().__init__(f"IAM Identity Center sign-in needed for profile {profile!r}: run `aws sso login --profile {profile}`")
        self.profile = profile
        self.cause = cause


@dataclass
class Credentials:
    access_key_id: str
    secret_access_key: str
    session_token: str | None
    expiration: datetime | None
    profile: str | None = None
    region: str | None = None

    def seconds_left(self, now: datetime | None = None) -> int | None:
        if not self.expiration:
            return None
        now = now or datetime.now(timezone.utc)
        return max(0, int((self.expiration - now).total_seconds()))

    @property
    def masked_key(self) -> str:
        """The access key ID as its first four and last four characters, the rest hidden."""
        k = self.access_key_id or ""
        return k[:4] + "****" + k[-4:] if len(k) > 8 else "****"


@dataclass
class Identity:
    account: str
    arn: str
    user_id: str

    @property
    def principal(self) -> str:
        """`role/session` for an assumed role, `user/name` for an IAM user."""
        tail = self.arn.split(":", 5)[-1]
        if tail.startswith("assumed-role/"):
            return tail[len("assumed-role/") :]
        return tail

    def to_dict(self) -> dict:
        return {"Account": self.account, "Arn": self.arn, "UserId": self.user_id}


def cli_cache() -> JSONFileCache:
    return JSONFileCache(os.path.expanduser(CLI_CACHE_DIR))


def make_session(profile: str, mfa_code: Callable[[str], str] | None = None) -> botocore.session.Session:
    """A botocore session for the profile, with the CLI's cache wired into the providers that assume roles."""
    session = botocore.session.Session(profile=profile)
    chain = session.get_component("credential_provider")
    cache = cli_cache()
    for name in ("assume-role", "assume-role-with-web-identity", "sso"):
        provider = chain.get_provider(name)
        if provider is not None:
            provider.cache = cache
    if mfa_code is not None:
        # botocore asks for the MFA code with getpass(); a UI passes its own prompter instead.
        chain.get_provider("assume-role")._prompter = mfa_code  # noqa: SLF001
    return session


def run_sso_login(profile: str) -> None:
    """`aws sso login --profile <name>`: the CLI opens the browser and caches the token in ~/.aws/sso/cache."""
    subprocess.run(["aws", "sso", "login", "--profile", profile], check=True)


def resolve(
    profile: str,
    *,
    mfa_code: Callable[[str], str] | None = None,
    sso_login: Callable[[str], None] | None = None,
    session_factory: Callable[..., botocore.session.Session] = make_session,
) -> Credentials:
    """Temporary credentials for a profile. If its Identity Center sign-in has expired, sign in once and retry."""
    for attempt in (1, 2):
        session = session_factory(profile, mfa_code=mfa_code)
        try:
            creds = session.get_credentials()
            if creds is None:
                raise RuntimeError(f"profile {profile!r} gave no credentials")
            frozen = creds.get_frozen_credentials()
        except (SSOError, TokenRetrievalError) as exc:
            if attempt == 1 and sso_login is not None:
                sso_login(profile)
                continue
            raise NeedsSsoLogin(profile, exc) from exc
        expiry = getattr(creds, "_expiry_time", None)
        if expiry is not None and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        return Credentials(
            access_key_id=frozen.access_key,
            secret_access_key=frozen.secret_key,
            session_token=frozen.token,
            expiration=expiry,
            profile=profile,
            region=session.get_config_variable("region"),
        )
    raise NeedsSsoLogin(profile)  # pragma: no cover


def from_environment(env: dict[str, str] | None = None) -> Credentials | None:
    """The credentials exported in this shell (by awsr or anything else), if any."""
    env = os.environ if env is None else env
    key, secret = env.get("AWS_ACCESS_KEY_ID"), env.get("AWS_SECRET_ACCESS_KEY")
    if not key or not secret:
        return None
    raw = env.get("AWS_CREDENTIAL_EXPIRATION") or env.get("AWSR_EXPIRATION")
    expiry = None
    if raw:
        try:
            expiry = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            expiry = None
    return Credentials(key, secret, env.get("AWS_SESSION_TOKEN"), expiry, env.get("AWSR_PROFILE"), env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION"))


def whoami(creds: Credentials, region: str | None = None) -> Identity:
    """STS GetCallerIdentity with these credentials. It needs no permissions, so it works for any valid key."""
    sts = boto3.client(
        "sts",
        region_name=region or creds.region or os.environ.get("AWS_REGION") or "us-east-1",
        aws_access_key_id=creds.access_key_id,
        aws_secret_access_key=creds.secret_access_key,
        aws_session_token=creds.session_token,
    )
    r = sts.get_caller_identity()
    return Identity(account=r["Account"], arn=r["Arn"], user_id=r["UserId"])
