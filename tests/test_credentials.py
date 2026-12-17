import json
import os
from datetime import datetime, timezone

import pytest
from botocore.exceptions import UnauthorizedSSOTokenError
from moto import mock_aws

from awsr.core import credentials as c
from awsr.core.exports import process_json, shell_exports


@mock_aws
def test_assume_role_profile_gives_temporary_credentials_and_caches_them(aws_home):
    creds = c.resolve("team-admin")
    assert creds.access_key_id.startswith("ASIA")
    assert creds.session_token
    assert creds.expiration and creds.expiration > datetime.now(timezone.utc)
    assert creds.region == "eu-west-2"
    ident = c.whoami(creds)
    assert ident.arn.startswith("arn:aws:sts::123456789012:assumed-role/team-admin/")
    assert ident.principal.startswith("team-admin/")
    # The same cache folder the AWS CLI uses, so `aws --profile team-admin` reuses it.
    cache = aws_home / ".aws" / "cli" / "cache"
    assert len(list(cache.glob("*.json"))) == 1


@mock_aws
def test_role_chaining_assumes_each_role_in_turn():
    ident = c.whoami(c.resolve("prod-deployer"))
    assert ":assumed-role/deployer/" in ident.arn


@mock_aws
def test_mfa_code_is_asked_through_the_callback():
    asked = []
    creds = c.resolve("mfa-admin", mfa_code=lambda prompt: asked.append(prompt) or "123456")
    assert asked and "mfa/alex" in asked[0]
    assert creds.session_token


def test_expired_sso_sign_in_runs_login_once_then_retries():
    calls, logins = [], []

    class FakeCreds:
        _expiry_time = datetime(2030, 1, 1, tzinfo=timezone.utc)

        def get_frozen_credentials(self):
            from botocore.credentials import ReadOnlyCredentials
            return ReadOnlyCredentials("ASIAFAKE00000001", "secret", "token")

    class FakeSession:
        def get_credentials(self):
            calls.append(1)
            if len(calls) == 1:
                raise UnauthorizedSSOTokenError()
            return FakeCreds()

        def get_config_variable(self, name):
            return "eu-west-2"

    creds = c.resolve("dev-admin", sso_login=logins.append, session_factory=lambda p, mfa_code=None: FakeSession())
    assert logins == ["dev-admin"] and len(calls) == 2
    assert creds.access_key_id == "ASIAFAKE00000001"


def test_expired_sso_without_login_raises_needs_sso_login():
    class FakeSession:
        def get_credentials(self):
            raise UnauthorizedSSOTokenError()

    with pytest.raises(c.NeedsSsoLogin) as e:
        c.resolve("dev-admin", session_factory=lambda p, mfa_code=None: FakeSession())
    assert "aws sso login --profile dev-admin" in str(e.value)


def test_masked_key_hides_the_middle():
    creds = c.Credentials("ASIAABCDEFGHIJKL1234", "s", "t", None)
    assert creds.masked_key == "ASIA****1234"


def test_from_environment_reads_exports():
    env = {"AWS_ACCESS_KEY_ID": "ASIAX", "AWS_SECRET_ACCESS_KEY": "s", "AWS_SESSION_TOKEN": "t",
           "AWS_CREDENTIAL_EXPIRATION": "2030-01-01T00:00:00Z", "AWSR_PROFILE": "dev-admin"}
    creds = c.from_environment(env)
    assert creds.profile == "dev-admin" and creds.expiration.year == 2030
    assert c.from_environment({}) is None


def test_exports_are_quoted_and_unset_aws_profile():
    creds = c.Credentials("ASIAX", "a/b+c=", "tok;en", datetime(2030, 1, 1, tzinfo=timezone.utc), "dev-admin", "eu-west-2")
    out = shell_exports(creds, "dev")
    assert out.startswith("unset AWS_PROFILE")
    assert "export AWS_SESSION_TOKEN='tok;en'" in out  # shell-quoted: nothing in a token can run as a command
    assert "export AWS_CREDENTIAL_EXPIRATION=2030-01-01T00:00:00Z" in out
    assert "export AWSR_ENV=dev" in out and "export AWS_REGION=eu-west-2" in out


def test_process_json_is_the_cli_format():
    creds = c.Credentials("ASIAX", "s", "t", datetime(2030, 1, 1, tzinfo=timezone.utc))
    d = json.loads(process_json(creds))
    assert d == {"Version": 1, "AccessKeyId": "ASIAX", "SecretAccessKey": "s", "SessionToken": "t", "Expiration": "2030-01-01T00:00:00Z"}
