"""The terminal UI: a searchable list of profiles grouped by environment, the current identity and a live expiry
countdown. Built with Textual. All AWS work goes through awsr.core."""

from __future__ import annotations

import subprocess
import webbrowser
from datetime import datetime, timezone
from typing import Callable

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, OptionList, RichLog, Static
from textual.widgets.option_list import Option

from .core import (
    Credentials,
    Identity,
    NeedsSsoLogin,
    Profile,
    console_url,
    from_environment,
    group_by_env,
    load_profiles,
    matches,
    region_destination,
    resolve,
    shell_exports,
    whoami,
)

ENV_LABELS = {"prod": "PRODUCTION", "staging": "STAGING", "dev": "DEVELOPMENT", "sandbox": "SANDBOX", "other": "OTHER"}


def countdown(seconds: int | None) -> str:
    if seconds is None:
        return "no expiry"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"


class MfaPrompt(ModalScreen[str]):
    """Asks for an MFA code inside the UI, instead of botocore's getpass() on a hidden terminal."""

    def __init__(self, prompt: str):
        super().__init__()
        self.prompt = prompt

    def compose(self) -> ComposeResult:
        with Vertical(id="mfa-box"):
            yield Label(self.prompt)
            yield Input(placeholder="6-digit code", id="mfa-code", password=True)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())


class RoleSwitcher(App[tuple[Credentials, str] | None]):
    TITLE = "awsr"
    CSS = """
    Screen { background: #0b1020; color: #e2e8f0; }
    #top { height: 3; padding: 0 1; background: #111833; border-bottom: solid #1e293b; }
    #brand { width: 22; content-align: left middle; text-style: bold; color: #a5b4fc; }
    #identity { width: 1fr; content-align: right middle; }
    #search { margin: 1 1 0 1; border: round #334155; background: #0f172a; }
    #search:focus { border: round #6366f1; }
    #body { height: 1fr; }
    #profiles { width: 3fr; margin: 1; border: round #334155; background: #0f172a; }
    #profiles:focus { border: round #6366f1; }
    #details { width: 2fr; margin: 1 1 1 0; padding: 1 2; border: round #334155; background: #0f172a; }
    #log { height: 6; margin: 0 1; border: round #1e293b; background: #0b1020; }
    #mfa-box { width: 50; height: auto; padding: 1 2; border: thick #ef4444; background: #111833; }
    MfaPrompt { align: center middle; }
    """
    BINDINGS = [
        Binding("enter", "assume", "Assume", priority=False),
        Binding("c", "console", "Console"),
        Binding("e", "copy_exports", "Copy exports"),
        Binding("l", "sso_login", "SSO login"),
        Binding("w", "whoami", "Who am I"),
        Binding("r", "refresh", "Refresh"),
        Binding("slash", "focus_search", "Search"),
        Binding("x", "done", "Exit with role"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        profiles_loader: Callable[[], list[Profile]] = load_profiles,
        resolver: Callable[..., Credentials] = resolve,
        identify: Callable[[Credentials], Identity] = whoami,
        make_console_url: Callable[..., str] = console_url,
        open_url: Callable[[str], object] = webbrowser.open,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        super().__init__()
        self._load = profiles_loader
        self._resolve = resolver
        self._identify = identify
        self._console_url = make_console_url
        self._open_url = open_url
        self._clock = clock
        self.profiles: list[Profile] = []
        self.creds: Credentials | None = from_environment()
        self.identity: Identity | None = None
        self.active: Profile | None = None

    # ---- layout -------------------------------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static(Text("awsr  role switcher"), id="brand")
            yield Static("", id="identity")
        yield Input(placeholder="Search profiles: name, account, role, environment...  (/)", id="search")
        with Horizontal(id="body"):
            yield OptionList(id="profiles")
            yield Static("", id="details")
        yield RichLog(id="log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self.action_refresh()
        self.set_interval(1, self._tick)
        self.query_one("#profiles", OptionList).focus()
        if self.creds and self.creds.profile:
            self.active = self._by_name(self.creds.profile)
        self._tick()

    # ---- rendering ----------------------------------------------------------------------------------------------
    def _by_name(self, name: str | None) -> Profile | None:
        return next((p for p in self.profiles if p.name == name), None)

    def _render_list(self, query: str = "") -> None:
        ol = self.query_one("#profiles", OptionList)
        ol.clear_options()
        shown = [p for p in self.profiles if not query or matches(p, query)]
        for env, items in group_by_env(shown).items():
            colour = items[0].colour
            head = Text(f" {ENV_LABELS.get(env, env.upper())} ", style=f"bold #0b1020 on {colour}")
            head.append(f"  {len(items)}", style="#64748b")
            ol.add_option(Option(head, disabled=True))
            for p in items:
                row = Text("  ")
                row.append("● ", style=colour)
                row.append(f"{p.name[:22]:<22}", style="bold" if p.env == "prod" else "")
                row.append(f" {p.account or '':<13}", style="#94a3b8")
                row.append(f" {(p.role or p.kind)[:20]}", style="#cbd5e1")
                ol.add_option(Option(row, id=p.name))
        if ol.option_count:
            first = next((i for i in range(ol.option_count) if not ol.get_option_at_index(i).disabled), None)
            if first is not None:
                ol.highlighted = first

    def _show_details(self, p: Profile | None) -> None:
        box = self.query_one("#details", Static)
        if p is None:
            box.update("No profile selected.")
            return
        t = Text()
        t.append(f"{p.name}\n", style=f"bold {p.colour}")
        t.append(f"{ENV_LABELS.get(p.env, p.env)}\n\n", style=p.colour)
        rows = [
            ("How", {"sso": "IAM Identity Center", "assume": "Assume role", "process": "credential_process", "base": "Base credentials"}[p.kind]),
            ("Account", p.account or "-"),
            ("Role", p.role or "-"),
            ("Region", p.region or "-"),
        ]
        if p.sso_session:
            rows.append(("SSO session", p.sso_session))
        if p.kind == "assume":
            rows.append(("Chain", "  <-  ".join(p.chain)))
            if p.chained:
                rows.append(("Note", "role chaining: 1 hour at most"))
        if p.mfa_serial:
            rows.append(("MFA", "asks for a code"))
        for k, v in rows:
            t.append(f"{k:<12}", style="#64748b")
            t.append(f"{v}\n")
        t.append("\nEnter assume  c console\ne copy exports  / search", style="#64748b")
        box.update(t)

    def _tick(self) -> None:
        bar = self.query_one("#identity", Static)
        if not self.creds:
            bar.update(Text("No role assumed", style="#64748b"))
            return
        left = self.creds.seconds_left(self._clock())
        env = self.active.env if self.active else "other"
        colour = self.active.colour if self.active else "#94a3b8"
        t = Text()
        t.append(f" {self.creds.profile or 'exported keys'} ", style=f"bold #0b1020 on {colour}")
        if self.identity:
            t.append(f"  {self.identity.principal}", style="#e2e8f0")
            t.append(f"  {self.identity.account}", style="#94a3b8")
        warn = left is not None and left < 600
        t.append(f"   expires in {countdown(left)}", style="bold #ef4444" if warn or env == "prod" and left == 0 else "#a5b4fc")
        bar.update(t)

    def _log(self, msg: str) -> None:
        stamp = self._clock().strftime("%H:%M:%S")
        self.query_one("#log", RichLog).write(f"[#64748b]{stamp}[/] {msg}")

    # ---- events -------------------------------------------------------------------------------------------------
    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self._render_list(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search":
            self.query_one("#profiles", OptionList).focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._show_details(self._by_name(event.option.id))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_assume()

    def _selected(self) -> Profile | None:
        ol = self.query_one("#profiles", OptionList)
        if ol.highlighted is None:
            return None
        return self._by_name(ol.get_option_at_index(ol.highlighted).id)

    # ---- actions ------------------------------------------------------------------------------------------------
    def action_refresh(self) -> None:
        self.profiles = self._load()
        self._render_list(self.query_one("#search", Input).value)
        self._log(f"Loaded {len(self.profiles)} profiles from your AWS config")

    def action_focus_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_assume(self) -> None:
        p = self._selected()
        if p:
            self._log(f"Assuming [bold {p.colour}]{p.name}[/] ...")
            self._assume(p)

    def _ask_mfa(self, prompt: str) -> str:
        return self.call_from_thread(self.push_screen_wait, MfaPrompt(prompt))

    @work(thread=True, exclusive=True)
    def _assume(self, p: Profile) -> None:
        try:
            creds = self._resolve(p.name, mfa_code=self._ask_mfa if p.mfa_serial else None)
        except NeedsSsoLogin:
            self.call_from_thread(self._log, f"[#f59e0b]IAM Identity Center sign-in expired for {p.name}: press l to sign in[/]")
            return
        except Exception as exc:  # shown in the log, never as a crash
            self.call_from_thread(self._log, f"[#ef4444]{type(exc).__name__}: {exc}[/]")
            return
        try:
            ident = self._identify(creds)
        except Exception as exc:
            self.call_from_thread(self._log, f"[#ef4444]GetCallerIdentity failed: {exc}[/]")
            return
        self.creds, self.identity, self.active = creds, ident, p
        self.call_from_thread(self._tick)
        self.call_from_thread(self._log, f"[{p.colour}]{ident.arn}[/]  key {creds.masked_key}")

    def action_whoami(self) -> None:
        if self.identity:
            self._log(f"{self.identity.arn} (account {self.identity.account})")
        else:
            self._log("No role assumed yet: pick a profile and press Enter")

    def action_sso_login(self) -> None:
        p = self._selected()
        if not p or p.kind != "sso":
            self._log("Pick an IAM Identity Center profile first")
            return
        with self.suspend():
            subprocess.run(["aws", "sso", "login", "--profile", p.name])
        self._log(f"Signed in for {p.sso_session or p.name}; press Enter to assume")

    @work(thread=True)
    def action_console(self) -> None:
        if not self.creds:
            self.call_from_thread(self._log, "Assume a role first")
            return
        try:
            url = self._console_url(self.creds, destination=region_destination(self.creds.region))
        except Exception as exc:
            self.call_from_thread(self._log, f"[#ef4444]Console link failed: {exc}[/]")
            return
        self._open_url(url)
        self.call_from_thread(self._log, "Opened the console in your browser (the link works for 15 minutes)")

    def action_copy_exports(self) -> None:
        if not self.creds:
            self._log("Assume a role first")
            return
        self.copy_to_clipboard(shell_exports(self.creds, self.active.env if self.active else None))
        self._log("Copied the exports to your clipboard (not shown). Paste them into a shell to use the role there")

    def action_done(self) -> None:
        self.exit((self.creds, self.active.env if self.active else "other") if self.creds else None)
