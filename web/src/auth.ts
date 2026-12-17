// Sign-in with Amazon Cognito managed login: the OAuth 2.0 authorization code grant with PKCE.
//
// 1. Make a random code_verifier, keep it in this tab, and send its SHA-256 (the code_challenge) to /oauth2/authorize.
// 2. Cognito shows its sign-in page, then sends the browser back to redirectUri with ?code=...
// 3. Swap the code and the verifier for tokens at /oauth2/token. Only this tab knows the verifier, so a stolen code
//    is useless. That is why a single-page app needs no client secret.
//
// Tokens live in sessionStorage: gone when the tab closes, not shared with other tabs.

import type { Config } from "./config";

export type Tokens = { accessToken: string; idToken: string; expiresAt: number };
export type User = { username: string; email?: string; groups: string[] };

const KEY = "awsr-portal-tokens";
const VERIFIER = "awsr-portal-pkce";
const STATE = "awsr-portal-state";

const b64url = (bytes: ArrayBuffer | Uint8Array) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

function random(n = 32) {
  const a = new Uint8Array(n);
  crypto.getRandomValues(a);
  return b64url(a);
}

async function challenge(verifier: string) {
  return b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
}

export async function signIn(cfg: Config) {
  const verifier = random(48);
  const state = random(16);
  sessionStorage.setItem(VERIFIER, verifier);
  sessionStorage.setItem(STATE, state);
  const q = new URLSearchParams({
    response_type: "code",
    client_id: cfg.clientId,
    redirect_uri: cfg.redirectUri,
    scope: "openid email profile",
    state,
    code_challenge_method: "S256",
    code_challenge: await challenge(verifier),
  });
  location.assign(`${cfg.cognitoDomain}/oauth2/authorize?${q}`);
}

/** On the way back from Cognito: swap ?code= for tokens. Returns null when this page load is not a callback. */
export async function handleCallback(cfg: Config): Promise<Tokens | null> {
  const p = new URLSearchParams(location.search);
  const code = p.get("code");
  if (!code) return null;
  history.replaceState(null, "", location.pathname); // the code is single-use; keep it out of history
  if (p.get("state") !== sessionStorage.getItem(STATE)) throw new Error("sign-in state did not match: try again");
  const verifier = sessionStorage.getItem(VERIFIER) || "";
  sessionStorage.removeItem(VERIFIER);
  sessionStorage.removeItem(STATE);
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: cfg.clientId,
    code,
    redirect_uri: cfg.redirectUri,
    code_verifier: verifier,
  });
  const r = cfg.mock
    ? mockToken(code)
    : await fetch(`${cfg.cognitoDomain}/oauth2/token`, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body,
      }).then((res) => (res.ok ? res.json() : Promise.reject(new Error("Cognito refused the sign-in code"))));
  const t: Tokens = { accessToken: r.access_token, idToken: r.id_token, expiresAt: Date.now() + r.expires_in * 1000 };
  sessionStorage.setItem(KEY, JSON.stringify(t));
  return t;
}

export function storedTokens(): Tokens | null {
  try {
    const t = JSON.parse(sessionStorage.getItem(KEY) || "null") as Tokens | null;
    return t && t.expiresAt > Date.now() + 30_000 ? t : null;
  } catch {
    return null;
  }
}

/** Read (not verify) the token's claims for display. The API Gateway JWT authorizer does the verifying. */
export function userOf(t: Tokens): User {
  const claims = (jwt: string) => JSON.parse(atob(jwt.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
  const a = claims(t.accessToken);
  const id = claims(t.idToken);
  return { username: a.username, email: id.email, groups: a["cognito:groups"] || [] };
}

export function signOut(cfg: Config) {
  sessionStorage.removeItem(KEY);
  const q = new URLSearchParams({ client_id: cfg.clientId, logout_uri: cfg.redirectUri });
  location.assign(cfg.mock ? cfg.redirectUri : `${cfg.cognitoDomain}/logout?${q}`);
}

// ---------------------------------------------------------------- mock mode (VITE_MOCK=1): no Cognito at all

function fakeJwt(claims: object) {
  const enc = (o: object) => b64url(new TextEncoder().encode(JSON.stringify(o)));
  return `${enc({ alg: "none" })}.${enc(claims)}.mock`;
}

function mockToken(code: string) {
  const [username, groups] = decodeURIComponent(code.replace(/^mock-/, "")).split("|");
  const g = groups ? groups.split(",") : ["developers"];
  return {
    access_token: fakeJwt({ username, "cognito:groups": g, client_id: "mock-client", token_use: "access" }),
    id_token: fakeJwt({ email: `${username}@example.com`, "cognito:username": username, token_use: "id" }),
    expires_in: 3600,
  };
}
