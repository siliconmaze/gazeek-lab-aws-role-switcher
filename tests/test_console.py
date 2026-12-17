import json
import urllib.parse

import pytest

from awsr.core.console import console_url, region_destination, signin_token_request
from awsr.core.credentials import Credentials

CREDS = Credentials("ASIAFAKE00000001", "secret/key+", "session-token", None)


def test_federation_flow_with_a_stubbed_endpoint():
    seen = []

    def fetch(url):
        seen.append(url)
        return json.dumps({"SigninToken": "TOKEN123"})

    url = console_url(CREDS, destination="https://eu-west-2.console.aws.amazon.com/", fetch=fetch)
    req = urllib.parse.urlparse(seen[0])
    q = urllib.parse.parse_qs(req.query)
    assert req.netloc == "signin.aws.amazon.com" and req.path == "/federation"
    assert q["Action"] == ["getSigninToken"]
    assert json.loads(q["Session"][0]) == {"sessionId": "ASIAFAKE00000001", "sessionKey": "secret/key+", "sessionToken": "session-token"}
    assert "SessionDuration" not in q  # left out by default: it fails for chained roles
    out = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert out["Action"] == ["login"] and out["SigninToken"] == ["TOKEN123"]
    assert out["Destination"] == ["https://eu-west-2.console.aws.amazon.com/"]
    assert "secret" not in url  # the login URL carries the token, never the key


def test_session_duration_is_sent_when_asked():
    q = urllib.parse.parse_qs(urllib.parse.urlparse(signin_token_request(CREDS, 3600)).query)
    assert q["SessionDuration"] == ["3600"]


def test_long_term_keys_are_refused():
    with pytest.raises(ValueError):
        console_url(Credentials("AKIAFAKE", "s", None, None), fetch=lambda u: "{}")


def test_bad_answer_is_a_clear_error():
    with pytest.raises(RuntimeError, match="SigninToken"):
        console_url(CREDS, fetch=lambda u: "<html>error</html>")


def test_region_destination():
    assert region_destination("eu-west-2") == "https://eu-west-2.console.aws.amazon.com/console/home?region=eu-west-2"
    assert region_destination(None) == "https://console.aws.amazon.com/"
