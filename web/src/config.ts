// Where the portal finds Cognito and the API. None of these values is a secret: they are in every page load anyway.
// Deployed: /config.json, written into the bucket by Terraform (infra/portal/site.tf). Local: web/.env.local.

export type Config = {
  region: string;
  cognitoDomain: string; // https://<prefix>.auth.<region>.amazoncognito.com
  clientId: string; // a public app client: no secret, PKCE instead
  apiUrl: string;
  redirectUri: string;
  mock: boolean;
};

const env = import.meta.env;
export const MOCK = env.VITE_MOCK === "1";

export async function loadConfig(): Promise<Config> {
  if (MOCK) {
    return {
      region: "eu-west-2",
      cognitoDomain: location.origin + "/mock-login",
      clientId: "mock-client",
      apiUrl: "mock://api",
      redirectUri: location.origin + "/",
      mock: true,
    };
  }
  if (env.VITE_COGNITO_DOMAIN) {
    return {
      region: env.VITE_REGION,
      cognitoDomain: env.VITE_COGNITO_DOMAIN,
      clientId: env.VITE_CLIENT_ID,
      apiUrl: env.VITE_API_URL,
      redirectUri: env.VITE_REDIRECT_URI || location.origin + "/",
      mock: false,
    };
  }
  const r = await fetch("/config.json", { cache: "no-store" });
  if (!r.ok) throw new Error("config.json is missing: run infra/deploy.sh, or set web/.env.local");
  return { ...(await r.json()), mock: false } as Config;
}
