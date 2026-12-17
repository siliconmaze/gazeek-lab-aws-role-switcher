"""Screenshots of the terminal UI and the web UI, against AWS Emulator, for the README and the article.

    .venv/bin/python e2e/screenshots.py            # emulator on :9297; writes docs/screenshots/*.svg
    .venv/bin/python e2e/screenshots.py --serve    # also runs the web UI and prints its URL, for a browser driver

Uses a throwaway HOME and config, creates the demo roles in the emulator, and deletes them afterwards.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
OUT = TOOL / "docs" / "screenshots"
PORT = os.environ.get("EMULATOR_PORT", "9297")
EMU = Path.home() / ".aws" / "emulator" / PORT
ACCT = "000000000000"  # the emulator's account
ROLES = ["dev-admin", "dev-developer", "staging-developer", "prod-readonly", "prod-deployer", "sandbox-alex"]

CONFIG = textwrap.dedent(f"""
    [default]
    region = us-east-1

    [sso-session acme]
    sso_start_url = https://acme.awsapps.com/start
    sso_region = eu-west-2

    [profile dev-admin]
    role_arn = arn:aws:iam::{ACCT}:role/dev-admin
    source_profile = default
    region = eu-west-2

    [profile dev-developer]
    role_arn = arn:aws:iam::{ACCT}:role/dev-developer
    source_profile = default
    region = eu-west-2

    [profile staging-developer]
    role_arn = arn:aws:iam::{ACCT}:role/staging-developer
    source_profile = default
    region = eu-west-2

    [profile prod-readonly]
    role_arn = arn:aws:iam::{ACCT}:role/prod-readonly
    source_profile = default
    region = eu-west-2

    [profile prod-deployer]
    role_arn = arn:aws:iam::{ACCT}:role/prod-deployer
    source_profile = prod-readonly
    role_session_name = alex-deploy
    region = eu-west-2

    [profile sandbox-alex]
    role_arn = arn:aws:iam::{ACCT}:role/sandbox-alex
    source_profile = default
    region = us-east-1

    [profile prod-billing]
    sso_session = acme
    sso_account_id = 111122223333
    sso_role_name = Billing
    region = eu-west-2
""")


def setup() -> None:
    os.environ.update({
        "AWS_ENDPOINT_URL": f"https://127.0.0.1:{PORT}",
        "AWS_CA_BUNDLE": str(EMU / "ca.pem"),
        "AWS_SHARED_CREDENTIALS_FILE": str(EMU / "emulator_credentials"),
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_DISABLE_HOST_PREFIX_INJECTION": "true",
    })
    for v in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_REGION", "AWS_DEFAULT_REGION"):
        os.environ.pop(v, None)
    home = Path(tempfile.mkdtemp(prefix="awsr-shots-"))
    (home / ".aws").mkdir()
    (home / ".aws" / "config").write_text(CONFIG)
    os.environ["HOME"] = str(home)
    os.environ["AWS_CONFIG_FILE"] = str(home / ".aws" / "config")
    trust = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":"arn:aws:iam::%s:root"},"Action":"sts:AssumeRole"}]}' % ACCT
    for r in ROLES:
        subprocess.run(["aws", "iam", "delete-role", "--role-name", r], capture_output=True)
        subprocess.run(["aws", "iam", "create-role", "--role-name", r, "--assume-role-policy-document", trust], check=True, capture_output=True)


def teardown() -> None:
    for r in ROLES:
        subprocess.run(["aws", "iam", "delete-role", "--role-name", r], capture_output=True)


async def tui_shots() -> None:
    from awsr.tui import RoleSwitcher

    OUT.mkdir(parents=True, exist_ok=True)
    app = RoleSwitcher(open_url=lambda u: None)
    async with app.run_test(size=(118, 34)) as pilot:
        await pilot.pause()
        # highlight dev-admin and assume it
        ol = app.query_one("#profiles")
        idx = next(i for i in range(ol.option_count) if ol.get_option_at_index(i).id == "dev-admin")
        ol.highlighted = idx
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause(0.3)
        app.save_screenshot(str(OUT / "tui-dev.svg"))
        await pilot.press("slash", *"prod")
        await pilot.press("enter")  # back to the list
        ol.highlighted = next(i for i in range(ol.option_count) if ol.get_option_at_index(i).id == "prod-deployer")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause(0.3)
        app.save_screenshot(str(OUT / "tui-prod-search.svg"))
    print("wrote", OUT / "tui-dev.svg", OUT / "tui-prod-search.svg")


def serve_web() -> None:
    from awsr.web.server import make_server

    server, state = make_server(5188)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"WEB http://127.0.0.1:{state.port}/#t={state.token}", flush=True)
    sys.stdin.readline()  # the browser driver closes stdin when it is done
    server.shutdown()


if __name__ == "__main__":
    setup()
    try:
        asyncio.run(tui_shots())
        if "--serve" in sys.argv:
            serve_web()
    finally:
        teardown()
