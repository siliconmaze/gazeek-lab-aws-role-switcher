// Calls to the portal API (API Gateway HTTP API + Lambda). The Cognito access token goes in the Authorization
// header; API Gateway's JWT authorizer checks it before the function runs.

import type { Config } from "./config";
import type { Tokens } from "./auth";

export type Env = "prod" | "staging" | "dev" | "sandbox" | "other";
export type Role = { id: string; label: string; env: Env; account: string; arn: string; description?: string };
export type Me = { username: string; groups: string[]; sessionName: string };
export type Assumed = {
  role: Role;
  assumedRoleArn: string;
  sourceIdentity: string;
  expiration: string;
  credentials: { accessKeyId: string; secretAccessKey: string; sessionToken: string };
  exports: string;
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function api(cfg: Config, tokens: Tokens) {
  async function call<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
    if (cfg.mock) return mock(method, path, body, tokens) as Promise<T>;
    const r = await fetch(cfg.apiUrl + path, {
      method,
      headers: { Authorization: `Bearer ${tokens.accessToken}`, ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new ApiError(r.status, data.error || data.message || `HTTP ${r.status}`);
    return data as T;
  }
  return {
    me: () => call<Me>("GET", "/me"),
    roles: () => call<{ roles: Role[] }>("GET", "/roles").then((r) => r.roles),
    assume: (roleId: string, durationSeconds: number) => call<Assumed>("POST", "/assume", { roleId, durationSeconds }),
    console: (roleId: string) => call<{ url: string; validForSeconds: number }>("POST", "/console", { roleId }),
  };
}

// ---------------------------------------------------------------- mock mode: the same answers the Lambda gives

const ACCOUNT = "111122223333";
const MOCK_ROLES: (Role & { groups: string[] })[] = [
  { id: "demo-readonly", label: "Demo read-only", env: "dev", account: ACCOUNT, arn: `arn:aws:iam::${ACCOUNT}:role/gazeek-dev-role-switcher-demo-readonly`, description: "Can only ask who it is. Safe to try.", groups: ["readonly", "developers"] },
  { id: "demo-dev", label: "Demo developer", env: "dev", account: ACCOUNT, arn: `arn:aws:iam::${ACCOUNT}:role/gazeek-dev-role-switcher-demo-dev`, description: "Can also list S3 buckets. Only the developers group gets it.", groups: ["developers"] },
  { id: "prod-readonly", label: "Production read-only (mock only)", env: "prod", account: "444455556666", arn: "arn:aws:iam::444455556666:role/example-prod-readonly", description: "How a production role looks. Not deployed.", groups: ["developers"] },
];

function mock(method: string, path: string, body: unknown, tokens: Tokens): Promise<unknown> {
  const claims = JSON.parse(atob(tokens.accessToken.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
  const groups: string[] = claims["cognito:groups"] || [];
  const user: string = claims.username;
  const mine = MOCK_ROLES.filter((r) => r.groups.some((g) => groups.includes(g)));
  const strip = ({ groups: _g, ...r }: Role & { groups: string[] }) => r;
  const wait = <T,>(v: T) => new Promise<T>((ok) => setTimeout(() => ok(v), 250));
  const fail = (s: number, m: string) => new Promise((_, no) => setTimeout(() => no(new ApiError(s, m)), 250));
  if (method === "GET" && path === "/me") return wait({ username: user, groups, sessionName: user });
  if (method === "GET" && path === "/roles") return wait({ roles: mine.map(strip) });
  const b = (body || {}) as { roleId?: string; durationSeconds?: number };
  const role = mine.find((r) => r.id === b.roleId);
  if (!role) return fail(403, "that role is not one of yours");
  if (path === "/console") return wait({ url: "https://signin.aws.amazon.com/federation?Action=login&SigninToken=MOCK", validForSeconds: 900 });
  const seconds = Math.max(900, Math.min(3600, b.durationSeconds || 900));
  const exp = new Date(Date.now() + seconds * 1000).toISOString().replace(/\.\d+Z$/, "Z");
  const key = "ASIAMOCK" + Math.random().toString(36).slice(2, 14).toUpperCase().padEnd(12, "X");
  const secret = "mockSecret" + Math.random().toString(36).slice(2).padEnd(30, "x");
  const token = "IQoJb3JpZ2luX2VjEMOCK" + "x".repeat(40);
  const exports = [
    "unset AWS_PROFILE AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION AWSR_PROFILE AWSR_ENV",
    `export AWS_ACCESS_KEY_ID=${key}`,
    `export AWS_SECRET_ACCESS_KEY=${secret}`,
    `export AWS_SESSION_TOKEN=${token}`,
    `export AWS_CREDENTIAL_EXPIRATION=${exp}`,
    ": 'AWSR_PROFILE and AWSR_ENV are for the awsr tool (prompt colour, whoami), not standard AWS variables. AWS ignores them.'",
    `export AWSR_PROFILE=${role.id}`,
    `export AWSR_ENV=${role.env}`,
    "export AWS_REGION=eu-west-2",
    "export AWS_DEFAULT_REGION=eu-west-2",
  ].join("\n") + "\n";
  return wait({
    role: strip(role),
    assumedRoleArn: `arn:aws:sts::${role.account}:assumed-role/${role.arn.split(":role/")[1]}/${user}`,
    sourceIdentity: user,
    expiration: exp,
    credentials: { accessKeyId: key, secretAccessKey: secret, sessionToken: token },
    exports,
  });
}
