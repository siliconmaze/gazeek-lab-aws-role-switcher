"""Read the team's profiles from ~/.aws/config, the way the AWS CLI reads them.

Nothing here touches the network or the credentials file. The config is parsed by botocore, the same parser the
AWS CLI uses, so a profile means exactly what it means to `aws --profile <name>`.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

import botocore.session

# Order in which environments are shown, and the colour each one gets everywhere (bash, terminal UI, web UI).
ENV_ORDER = ["prod", "staging", "dev", "sandbox", "other"]
ENV_COLOURS = {
    "prod": "#ef4444",  # red: be careful
    "staging": "#f59e0b",
    "dev": "#22c55e",
    "sandbox": "#38bdf8",
    "other": "#94a3b8",
}

_ENV_PATTERNS = [
    ("prod", re.compile(r"(^|[-_.])(prod|production|prd|live)($|[-_.])")),
    ("staging", re.compile(r"(^|[-_.])(stag|stage|staging|uat|preprod|qa)($|[-_.])")),
    ("dev", re.compile(r"(^|[-_.])(dev|develop|development|test)($|[-_.])")),
    ("sandbox", re.compile(r"(^|[-_.])(sandbox|sbx|play|lab)($|[-_.])")),
]

_ROLE_ARN = re.compile(r"^arn:aws[\w-]*:iam::(\d{12}):role/(?:.*/)?([\w+=,.@-]+)$")


@dataclass
class Profile:
    """One profile from ~/.aws/config, described for people."""

    name: str
    kind: str  # "sso", "assume", "process", "base"
    env: str
    account: str | None = None
    role: str | None = None
    region: str | None = None
    source: str | None = None  # source_profile, or credential_source
    sso_session: str | None = None
    sso_start_url: str | None = None
    mfa_serial: str | None = None
    duration_seconds: int | None = None
    chain: list[str] = field(default_factory=list)  # this profile, then each source_profile in turn

    @property
    def colour(self) -> str:
        return ENV_COLOURS.get(self.env, ENV_COLOURS["other"])

    @property
    def chained(self) -> bool:
        """True when getting this profile's credentials assumes one role with another role's credentials."""
        return self.kind == "assume" and len(self.chain) > 2

    def to_dict(self) -> dict:
        d = asdict(self)
        d["colour"] = self.colour
        d["chained"] = self.chained
        return d


def classify_env(name: str, explicit: str | None = None) -> str:
    """The environment a profile belongs to: `awsr_env` in the profile wins, then words in its name."""
    if explicit:
        value = explicit.strip().lower()
        return value if value in ENV_COLOURS else "other"
    lowered = name.lower()
    for env, pattern in _ENV_PATTERNS:
        if pattern.search(lowered):
            return env
    return "other"


def parse_role_arn(arn: str | None) -> tuple[str | None, str | None]:
    """(account id, role name) from a role ARN, or (None, None)."""
    if not arn:
        return None, None
    m = _ROLE_ARN.match(arn.strip())
    return (m.group(1), m.group(2)) if m else (None, None)


def _chain(name: str, profiles: dict[str, dict]) -> list[str]:
    chain, seen = [name], {name}
    current = profiles.get(name, {})
    while current.get("role_arn") and current.get("source_profile"):
        nxt = current["source_profile"]
        chain.append(nxt)
        if nxt in seen:  # a profile that sources itself: the CLI allows it once (role from its own keys)
            break
        seen.add(nxt)
        current = profiles.get(nxt, {})
    if current.get("credential_source"):
        chain.append(f"({current['credential_source']})")
    return chain


def describe(name: str, cfg: dict, profiles: dict[str, dict], sso_sessions: dict[str, dict]) -> Profile:
    session_name = cfg.get("sso_session")
    session = sso_sessions.get(session_name or "", {})
    if cfg.get("sso_account_id") or cfg.get("sso_role_name"):
        kind = "sso"
        account, role = cfg.get("sso_account_id"), cfg.get("sso_role_name")
    elif cfg.get("role_arn"):
        kind = "assume"
        account, role = parse_role_arn(cfg.get("role_arn"))
    elif cfg.get("credential_process"):
        kind, account, role = "process", None, None
    else:
        kind, account, role = "base", None, None
    duration = cfg.get("duration_seconds")
    return Profile(
        name=name,
        kind=kind,
        env=classify_env(name, cfg.get("awsr_env")),
        account=account,
        role=role,
        region=cfg.get("region"),
        source=cfg.get("source_profile") or cfg.get("credential_source"),
        sso_session=session_name,
        sso_start_url=session.get("sso_start_url") or cfg.get("sso_start_url"),
        mfa_serial=cfg.get("mfa_serial"),
        duration_seconds=int(duration) if duration and str(duration).isdigit() else None,
        chain=_chain(name, profiles) if kind == "assume" else [name],
    )


def load_profiles(session: botocore.session.Session | None = None) -> list[Profile]:
    """Every profile in the config file (AWS_CONFIG_FILE or ~/.aws/config), sorted by environment, then name."""
    session = session or botocore.session.Session()
    full = session.full_config
    profiles: dict[str, dict] = full.get("profiles", {})
    sso_sessions: dict[str, dict] = full.get("sso_sessions", {})
    out = [describe(n, c, profiles, sso_sessions) for n, c in profiles.items()]
    return sort_profiles(out)


def sort_profiles(profiles: list[Profile]) -> list[Profile]:
    rank = {e: i for i, e in enumerate(ENV_ORDER)}
    return sorted(profiles, key=lambda p: (rank.get(p.env, len(ENV_ORDER)), p.name))


def group_by_env(profiles: list[Profile]) -> dict[str, list[Profile]]:
    groups: dict[str, list[Profile]] = {}
    for p in sort_profiles(profiles):
        groups.setdefault(p.env, []).append(p)
    return groups


def matches(profile: Profile, query: str) -> bool:
    """Every word of the query appears somewhere in the profile's name, env, account, role or region."""
    hay = " ".join(str(x) for x in (profile.name, profile.env, profile.account, profile.role, profile.region, profile.kind) if x).lower()
    return all(word in hay for word in query.lower().split())
