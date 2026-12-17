"""The reusable core: profiles, credentials, console URLs and exports. No UI code lives here, so a server
(for example a Lambda function behind a team portal) can import it as it is."""

from .console import console_url, region_destination
from .credentials import Credentials, Identity, NeedsSsoLogin, from_environment, resolve, run_sso_login, whoami
from .exports import process_json, shell_exports
from .profiles import ENV_COLOURS, ENV_ORDER, Profile, group_by_env, load_profiles, matches

__all__ = [
    "Credentials", "Identity", "NeedsSsoLogin", "Profile", "ENV_COLOURS", "ENV_ORDER",
    "console_url", "region_destination", "from_environment", "resolve", "run_sso_login", "whoami",
    "process_json", "shell_exports", "group_by_env", "load_profiles", "matches",
]
