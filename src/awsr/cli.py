"""awsr-py: the command line. `awsr-py --help` lists the commands."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser

from . import __version__
from .core import (
    NeedsSsoLogin,
    console_url,
    from_environment,
    load_profiles,
    matches,
    process_json,
    region_destination,
    resolve,
    run_sso_login,
    shell_exports,
    whoami,
)


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _countdown(seconds: int | None) -> str:
    if seconds is None:
        return "no expiry (long-term keys)"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s:02d}s"


def _find(name: str):
    for p in load_profiles():
        if p.name == name:
            return p
    return None


def cmd_list(args) -> int:
    profiles = [p for p in load_profiles() if not args.filter or matches(p, args.filter)]
    if args.json:
        print(json.dumps([p.to_dict() for p in profiles], indent=2))
        return 0
    for p in profiles:
        print(f"{p.env:8} {p.name:28} {p.kind:7} {p.account or '-':13} {p.role or '-':28} {p.region or '-'}")
    return 0


def cmd_assume(args) -> int:
    profile = _find(args.profile)
    if profile is None:
        _err(f"awsr: no profile named {args.profile!r} in your AWS config")
        return 2
    try:
        creds = resolve(args.profile, sso_login=None if args.no_sso_login else _sso_login_to_stderr)
    except NeedsSsoLogin as exc:
        _err(f"awsr: {exc}")
        return 3
    if args.export:
        sys.stdout.write(shell_exports(creds, profile.env))
    elif args.json:
        print(process_json(creds))
    else:
        ident = whoami(creds)
        print(f"{ident.arn}\naccount {ident.account}  key {creds.masked_key}  expires in {_countdown(creds.seconds_left())}")
        _err("(nothing exported: use `eval \"$(awsr-py assume NAME --export)\"`, or the bash `awsr NAME`)")
    return 0


def _sso_login_to_stderr(profile: str) -> None:
    # `aws sso login` prints to stdout; keep stdout clean for `eval`.
    import subprocess

    subprocess.run(["aws", "sso", "login", "--profile", profile], check=True, stdout=sys.stderr)


def cmd_whoami(args) -> int:
    creds = resolve(args.profile) if args.profile else from_environment()
    if creds is None:
        _err("awsr: no credentials exported in this shell; pass --profile NAME")
        return 2
    ident = whoami(creds)
    left = creds.seconds_left()
    if args.json:
        print(json.dumps({**ident.to_dict(), "Profile": creds.profile, "SecondsLeft": left}, indent=2))
    else:
        print(f"{ident.principal}  ({ident.account})  expires in {_countdown(left)}")
    return 0


def cmd_console(args) -> int:
    creds = resolve(args.profile, sso_login=_sso_login_to_stderr) if args.profile else from_environment()
    if creds is None:
        _err("awsr: no credentials exported in this shell; pass a profile name")
        return 2
    url = console_url(creds, destination=args.destination or region_destination(creds.region))
    if args.open:
        webbrowser.open(url)
        _err("awsr: opened the console in your browser (the link works once, for 15 minutes)")
    else:
        print(url)
        _err("awsr: this link signs anyone in as this role for 15 minutes: don't paste it anywhere")
    return 0


def cmd_ui(args) -> int:
    from .tui import RoleSwitcher

    app = RoleSwitcher()
    result = app.run()
    if result is not None and args.export:
        creds, env = result
        sys.stdout.write(shell_exports(creds, env))
    return 0


def cmd_web(args) -> int:
    from .web.server import serve

    serve(port=args.port, open_browser=not args.no_browser)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="awsr-py", description="Switch AWS roles from your ~/.aws/config profiles.")
    p.add_argument("--version", action="version", version=f"awsr {__version__}")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("list", help="list profiles, grouped by environment")
    s.add_argument("filter", nargs="?", help="only profiles matching these words")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("assume", help="get credentials for a profile")
    s.add_argument("profile")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--export", action="store_true", help="print shell exports, for eval")
    g.add_argument("--json", action="store_true", help="print credential_process JSON")
    s.add_argument("--no-sso-login", action="store_true", help="fail instead of running aws sso login")
    s.set_defaults(fn=cmd_assume)

    s = sub.add_parser("whoami", help="who the current credentials belong to, and when they expire")
    s.add_argument("--profile")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_whoami)

    s = sub.add_parser("console", help="a console sign-in URL for a profile or the exported credentials")
    s.add_argument("profile", nargs="?")
    s.add_argument("--destination", help="console page to open (default: the Region's home page)")
    s.add_argument("--open", action="store_true", help="open it in your browser instead of printing it")
    s.set_defaults(fn=cmd_console)

    s = sub.add_parser("ui", help="the terminal UI")
    s.add_argument("--export", action="store_true", help="on exit, print exports for the role you picked")
    s.set_defaults(fn=cmd_ui)

    s = sub.add_parser("web", help="the local web UI, on 127.0.0.1 only")
    s.add_argument("--port", type=int, default=5188)
    s.add_argument("--no-browser", action="store_true", help="print the link instead of opening it")
    s.set_defaults(fn=cmd_web)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        if sys.stdin.isatty() and sys.stderr.isatty():
            args = parser.parse_args(["ui", *(argv or [])])
        else:
            parser.print_help()
            return 0
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # one clear line, not a traceback
        _err(f"awsr: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
