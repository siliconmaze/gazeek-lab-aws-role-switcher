import os
import textwrap

import pytest

CONFIG = textwrap.dedent("""
    [default]
    region = eu-west-2

    [sso-session acme]
    sso_start_url = https://acme.awsapps.com/start
    sso_region = eu-west-2

    [profile dev-admin]
    sso_session = acme
    sso_account_id = 111122223333
    sso_role_name = AdministratorAccess
    region = eu-west-2

    [profile prod-readonly]
    sso_session = acme
    sso_account_id = 444455556666
    sso_role_name = ReadOnlyAccess
    region = eu-west-2

    [profile team-readonly]
    region = eu-west-2

    [profile team-admin]
    role_arn = arn:aws:iam::123456789012:role/team-admin
    source_profile = team-readonly
    region = eu-west-2
    awsr_env = staging

    [profile prod-deployer]
    role_arn = arn:aws:iam::123456789012:role/deployer
    source_profile = team-admin
    region = eu-west-2

    [profile mfa-admin]
    role_arn = arn:aws:iam::123456789012:role/team-admin
    source_profile = team-readonly
    mfa_serial = arn:aws:iam::123456789012:mfa/alex

    [profile tooling]
    credential_process = /bin/echo nothing
""")

# Fake keys for moto: moto accepts any key, and nothing leaves the machine.
CREDENTIALS = textwrap.dedent("""
    [team-readonly]
    aws_access_key_id = AKIAFAKEFAKEFAKE0001
    aws_secret_access_key = fakefakefakefakefakefakefakefakefakefake
""")


@pytest.fixture(autouse=True)
def aws_home(tmp_path, monkeypatch):
    """Every test gets its own HOME and AWS files, so no test can read or write your real ~/.aws."""
    home = tmp_path / "home"
    (home / ".aws").mkdir(parents=True)
    cfg = home / ".aws" / "config"
    cfg.write_text(CONFIG)
    creds = home / ".aws" / "credentials"
    creds.write_text(CREDENTIALS)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(creds))
    for var in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                "AWS_CREDENTIAL_EXPIRATION", "AWSR_PROFILE", "AWS_ENDPOINT_URL", "AWS_REGION", "AWS_DEFAULT_REGION"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    return home
