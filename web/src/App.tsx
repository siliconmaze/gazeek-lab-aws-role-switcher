import { useEffect, useMemo, useState } from "react";
import { ThemeToggle } from "./theme";
import { api, ApiError, type Assumed, type Env, type Me, type Role } from "./api";
import { handleCallback, signIn, signOut, storedTokens, userOf, type Tokens } from "./auth";
import { loadConfig, type Config } from "./config";

// The same order, names and colours as the part 3 tool (awsr.core.profiles ENV_ORDER / ENV_COLOURS).
const ENV_ORDER: Env[] = ["prod", "staging", "dev", "sandbox", "other"];
const ENV_NAME: Record<Env, string> = { prod: "Production", staging: "Staging", dev: "Development", sandbox: "Sandbox", other: "Other" };
const DURATIONS = [
  { s: 900, label: "15 min" },
  { s: 1800, label: "30 min" },
  { s: 3600, label: "1 hour" },
];

type Session = Assumed & { _at: number };

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const mask = (text: string) =>
  text.replace(/(AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)=(\S+)/g, (_m, k: string, v: string) => `${k}=${v.slice(0, 4)}${"•".repeat(12)}`);

export default function App() {
  const [cfg, setCfg] = useState<Config | null>(null);
  const [tokens, setTokens] = useState<Tokens | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const c = await loadConfig();
        setCfg(c);
        setTokens((await handleCallback(c)) || storedTokens());
      } catch (e) {
        setError((e as Error).message);
      }
    })();
  }, []);

  if (error) return <Shell><div className="card notice err">{error}</div></Shell>;
  if (!cfg) return <Shell><div className="card notice">Loading…</div></Shell>;
  if (!tokens) return <SignedOut cfg={cfg} />;
  return <Portal cfg={cfg} tokens={tokens} />;
}

function Shell({ children, right }: { children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="wrap">
      <header>
        <div className="logo">aw</div>
        <div className="brand">
          <h1>awsr portal</h1>
          <p>AWS role switcher, for the whole team</p>
        </div>
        <div className="spacer" />
        <ThemeToggle />
        {right}
      </header>
      {children}
      <p className="foot">
        Keys come from AWS STS for one role at a time and last at most an hour. Nothing is stored on a server.{" "}
        <a href="https://gazeek.com/blog/aws-role-switcher-web-app-serverless" rel="noreferrer">How it works</a>
      </p>
    </div>
  );
}

function SignedOut({ cfg }: { cfg: Config }) {
  return (
    <Shell>
      <div className="card hero">
        <h2>Sign in to switch roles</h2>
        <p>
          Sign in with your team account. You will see only the AWS roles your group may use, get keys that expire in
          minutes, and every session carries your name into AWS CloudTrail.
        </p>
        <button className="btn primary big" onClick={() => signIn(cfg)} data-testid="sign-in">
          Sign in
        </button>
        {cfg.mock && <p className="meta">Mock mode: no Amazon Cognito, no AWS. Nothing leaves this browser.</p>}
      </div>
    </Shell>
  );
}

function Portal({ cfg, tokens }: { cfg: Config; tokens: Tokens }) {
  const client = useMemo(() => api(cfg, tokens), [cfg, tokens]);
  const user = useMemo(() => userOf(tokens), [tokens]);
  const [roles, setRoles] = useState<Role[] | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [duration, setDuration] = useState(900);
  const [now, setNow] = useState(Date.now());
  const [toast, setToast] = useState<{ msg: string; err?: boolean } | null>(null);
  const [showWho, setShowWho] = useState(false);
  const [copied, setCopied] = useState(false);

  const say = (msg: string, err = false) => {
    setToast({ msg, err });
    setTimeout(() => setToast(null), 3200);
  };
  const fail = (e: unknown) => {
    if (e instanceof ApiError && e.status === 401) return signOut(cfg);
    say((e as Error).message, true);
  };

  useEffect(() => {
    client.roles().then(setRoles).catch(fail);
    client.me().then(setMe).catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client]);

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const expiresAt = session ? Date.parse(session.expiration) : 0;
  const left = session ? Math.max(0, Math.round((expiresAt - now) / 1000)) : 0;
  const total = session ? Math.max(1, Math.round((expiresAt - session._at) / 1000)) : 1;
  useEffect(() => {
    if (session && left === 0) {
      setSession(null);
      say("Those keys have expired. Assume the role again for new ones.", true);
    }
  }, [left, session]);

  async function assume(r: Role) {
    setBusy(r.id);
    try {
      const s = await client.assume(r.id, duration);
      setSession({ ...s, _at: Date.now() });
      say(`You are now ${r.label}`);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  }

  async function openConsole() {
    if (!session) return;
    setBusy("console");
    // Open the tab now, inside the click, so no pop-up blocker steps in; cut its link back to this page.
    const w = window.open("", "_blank");
    if (w) w.opener = null;
    try {
      const { url } = await client.console(session.role.id);
      if (w) w.location.href = url;
      else location.assign(url);
    } catch (e) {
      w?.close();
      fail(e);
    } finally {
      setBusy(null);
    }
  }

  async function copyExports() {
    if (!session) return;
    try {
      await navigator.clipboard.writeText(session.exports);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2500);
      say("Copied. Paste into a bash or zsh terminal, then run aws commands as this role.");
    } catch {
      say("The browser would not copy. Select the text and copy it yourself.", true);
    }
  }

  const groups = ENV_ORDER.map((env) => ({ env, items: (roles || []).filter((r) => (r.env || "other") === env) })).filter((g) => g.items.length);
  const env = session?.role.env || "other";

  return (
    <Shell
      right={
        <div className="userbar">
          <span className="user" title={user.email}>
            <b>●</b> {user.username}
          </span>
          <button className="btn danger" onClick={() => signOut(cfg)} data-testid="sign-out">
            Sign out
          </button>
        </div>
      }
    >
      <div className="grid">
        <main>
          <div className="toolbar">
            <span className="meta">Keys last</span>
            <div className="seg" role="radiogroup" aria-label="How long the keys last">
              {DURATIONS.map((d) => (
                <button key={d.s} role="radio" aria-checked={duration === d.s} className={duration === d.s ? "on" : ""} onClick={() => setDuration(d.s)}>
                  {d.label}
                </button>
              ))}
            </div>
          </div>
          {roles === null && <div className="empty-list">Loading your roles…</div>}
          {roles?.length === 0 && <div className="empty-list">No roles for your groups yet. Ask an admin to add you to one.</div>}
          {groups.map((g) => (
            <section className="group" key={g.env}>
              <h2>
                <span className="dot" style={{ background: `var(--${g.env})` }} />
                {ENV_NAME[g.env]} <span className="n">{g.items.length}</span>
              </h2>
              <div className="list">
                {g.items.map((r) => (
                  <div className={`row ${r.env} ${session?.role.id === r.id ? "active" : ""}`} key={r.id} data-testid={`role-${r.id}`}>
                    <div className="stripe" style={{ background: `var(--${r.env})` }} />
                    <div className="body">
                      <div className="name">{r.label}</div>
                      <div className="sub">
                        <span className="chip">{r.account}</span>
                        <span className="arn">{r.arn.split(":role/")[1]}</span>
                      </div>
                      {r.description && <div className="desc">{r.description}</div>}
                    </div>
                    <button className={`btn ${r.env === "prod" ? "prod" : ""}`} disabled={busy !== null} onClick={() => assume(r)}>
                      {busy === r.id ? "…" : session?.role.id === r.id ? "Renew" : "Assume"}
                    </button>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </main>

        <aside className={`card session ${session ? "" : "empty"} ${env === "prod" && session ? "is-prod" : ""}`} aria-live="polite" data-testid="session">
          <span className="badge" style={{ background: `var(--${session ? env : "other"})` }}>
            {session ? ENV_NAME[env] : "No role"}
          </span>
          <div className="who">{session ? session.assumedRoleArn.split(":assumed-role/")[1] : "Pick a role and press Assume"}</div>
          <div className="meta">
            {session ? (
              <>
                Account {session.role.account} · source identity <b>{session.sourceIdentity}</b>
              </>
            ) : (
              "The roles listed are the ones your Cognito groups allow."
            )}
          </div>
          <div className="timer">
            <span className="t" data-testid="countdown">{session ? mmss(left) : "--:--"}</span>
            <span className="l">left</span>
          </div>
          <div className="bar">
            <i style={{ width: session ? `${(100 * left) / total}%` : 0 }} />
          </div>
          {session && env === "prod" && (
            <div className="prod-warn">
              You are in <b>production</b>. Every command in a shell with these exports runs against it.
            </div>
          )}
          <div className="actions">
            <button className="btn primary" disabled={!session || busy !== null} onClick={openConsole} data-testid="open-console">
              {busy === "console" ? "Opening…" : "Open console"}
            </button>
            <button className="btn" disabled={!session} onClick={copyExports} data-testid="copy-exports">
              {copied ? "Copied" : "Copy for CLI"}
            </button>
            <button className="btn" onClick={() => setShowWho((v) => !v)} data-testid="who-am-i" aria-expanded={showWho}>
              Who am I
            </button>
            <button className="btn danger" disabled={!session} onClick={() => setSession(null)}>
              Forget role
            </button>
          </div>
          {showWho && (
            <dl className="whoami" data-testid="whoami">
              <dt>Signed in as</dt>
              <dd>{me?.username || user.username}</dd>
              <dt>Groups</dt>
              <dd>{(me?.groups || user.groups).map((g) => <span className="chip" key={g}>{g}</span>)}</dd>
              <dt>Session name in CloudTrail</dt>
              <dd>{me?.sessionName || "…"}</dd>
              <dt>AWS identity now</dt>
              <dd>{session ? session.assumedRoleArn : "none: no role assumed"}</dd>
            </dl>
          )}
          {session && (
            <div className="exports-box">
              <div className="exports-head">
                <span>For your terminal (bash, zsh)</span>
                <button className="btn small" onClick={copyExports} data-testid="copy-exports-inline" aria-label="Copy the exports for your terminal">
                  {copied ? "Copied" : "Copy"}
                </button>
              </div>
              <pre className="exports" aria-label="Shell exports, secrets hidden" data-testid="exports">
                {mask(session.exports)}
              </pre>
              <p className="exports-note">The copy has the full keys; they are hidden here only.</p>
            </div>
          )}
        </aside>
      </div>
      {toast && (
        <div className={`toast show ${toast.err ? "err" : ""}`} role="status">
          {toast.msg}
        </div>
      )}
    </Shell>
  );
}
