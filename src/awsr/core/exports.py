"""Turn credentials into shell exports or the credential_process JSON format."""

from __future__ import annotations

import json
import shlex

from .credentials import Credentials


def iso(dt) -> str | None:
    return dt.isoformat().replace("+00:00", "Z") if dt else None


# Said in the exports themselves, since people read them before pasting: these two are not AWS settings.
# A `:` no-op, not a # comment: interactive zsh (the macOS default) has no comments unless INTERACTIVE_COMMENTS is set,
# so a pasted "# AWSR_*" line fails with "no matches found". Single quotes: nothing in it is expanded.
AWSR_NOTE = ": 'AWSR_PROFILE and AWSR_ENV are for the awsr tool (prompt colour, whoami), not standard AWS variables. AWS ignores them.'"


def shell_exports(creds: Credentials, env: str | None = None) -> str:
    """Lines to `eval` in bash or zsh. AWS_PROFILE is unset so nothing else competes with the exported keys."""
    pairs = [
        ("AWS_ACCESS_KEY_ID", creds.access_key_id),
        ("AWS_SECRET_ACCESS_KEY", creds.secret_access_key),
        ("AWS_SESSION_TOKEN", creds.session_token),
        ("AWS_CREDENTIAL_EXPIRATION", iso(creds.expiration)),
        ("AWSR_PROFILE", creds.profile),
        ("AWSR_ENV", env),
    ]
    if creds.region:
        pairs += [("AWS_REGION", creds.region), ("AWS_DEFAULT_REGION", creds.region)]
    lines = ["unset AWS_PROFILE AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION AWSR_PROFILE AWSR_ENV"]
    for k, v in pairs:
        if not v:
            continue
        if k == "AWSR_PROFILE":
            lines.append(AWSR_NOTE)
        lines.append(f"export {k}={shlex.quote(v)}")
    return "\n".join(lines) + "\n"


def process_json(creds: Credentials) -> str:
    """The format the AWS CLI expects from a credential_process command (Version 1)."""
    out = {"Version": 1, "AccessKeyId": creds.access_key_id, "SecretAccessKey": creds.secret_access_key}
    if creds.session_token:
        out["SessionToken"] = creds.session_token
    if creds.expiration:
        out["Expiration"] = iso(creds.expiration)
    return json.dumps(out, indent=2)
