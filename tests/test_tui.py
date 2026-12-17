from datetime import datetime, timedelta, timezone

import pytest
from textual.widgets import OptionList

from awsr.core.credentials import Credentials, Identity
from awsr.tui import RoleSwitcher, countdown

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def make_app(opened=None):
    def resolver(name, mfa_code=None):
        return Credentials("ASIAFAKEFAKE00001234", "s", "t", NOW + timedelta(minutes=42), name, "eu-west-2")

    return RoleSwitcher(
        resolver=resolver,
        identify=lambda c: Identity("123456789012", f"arn:aws:sts::123456789012:assumed-role/{c.profile}/alex", "AROA:alex"),
        make_console_url=lambda c, destination: "https://signin.aws.amazon.com/federation?Action=login",
        open_url=(opened.append if opened is not None else (lambda u: None)),
        clock=lambda: NOW,
    )


def visible_ids(app):
    ol = app.query_one("#profiles", OptionList)
    return [ol.get_option_at_index(i).id for i in range(ol.option_count) if ol.get_option_at_index(i).id]


@pytest.mark.asyncio
async def test_search_filters_the_list():
    app = make_app()
    async with app.run_test(size=(120, 36)) as pilot:
        assert "dev-admin" in visible_ids(app)
        await pilot.press("slash", *"prod")
        await pilot.pause()
        assert visible_ids(app) == ["prod-deployer", "prod-readonly"]


@pytest.mark.asyncio
async def test_enter_assumes_and_shows_identity_and_countdown():
    opened = []
    app = make_app(opened)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.identity and app.identity.principal.endswith("/alex")
        assert app.creds.seconds_left(NOW) == 42 * 60
        await pilot.press("c")
        await app.workers.wait_for_complete()
        assert opened and opened[0].startswith("https://signin.aws.amazon.com/")


def test_countdown():
    assert countdown(3725) == "1:02:05"
    assert countdown(None) == "no expiry"
