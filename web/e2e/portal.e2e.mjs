// End-to-end check of the portal in mock mode (no Cognito, no AWS), with screenshots at phone and desktop width.
//   npm run shots
// Starts its own Vite server on 5187 (fails if the port is taken), drives headless Chromium, stops the server.

import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, "..");
const shots = join(web, "screenshots");
const PORT = 5187;
const BASE = `http://localhost:${PORT}`;
mkdirSync(shots, { recursive: true });

function assert(ok, what) {
  if (!ok) throw new Error(`FAILED: ${what}`);
  console.log(`ok - ${what}`);
}

async function startServer() {
  const proc = spawn("npx", ["vite", "--port", String(PORT), "--strictPort"], {
    cwd: web,
    env: { ...process.env, VITE_MOCK: "1" },
    stdio: ["ignore", "pipe", "pipe"],
    detached: true,
  });
  let out = "";
  proc.stdout.on("data", (d) => (out += d));
  proc.stderr.on("data", (d) => (out += d));
  for (let i = 0; i < 100; i++) {
    if (proc.exitCode !== null) throw new Error(`vite exited:\n${out}`);
    try {
      if ((await fetch(BASE)).ok) return proc;
    } catch {}
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`vite did not start:\n${out}`);
}

async function flow(browser, width, height, tag) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 2, colorScheme: "dark" });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));

  await page.goto(BASE);
  await page.getByTestId("sign-in").waitFor();
  await page.screenshot({ path: join(shots, `1-signed-out-${tag}.png`), fullPage: true });

  // Sign in: PKCE redirect to the (mock) managed login page and back with ?code=
  await page.getByTestId("sign-in").click();
  await page.waitForURL(/\/mock-login\/oauth2\/authorize\?/);
  const authorize = new URL(page.url());
  assert(authorize.searchParams.get("code_challenge_method") === "S256" && authorize.searchParams.get("code_challenge")?.length === 43, `${tag}: sign-in sends a PKCE S256 challenge`);
  assert(authorize.searchParams.get("redirect_uri") === `${BASE}/`, `${tag}: callback is http://localhost:${PORT}/`);
  await page.screenshot({ path: join(shots, `2-sign-in-${tag}.png`), fullPage: true });
  await page.getByTestId("mock-submit").click();
  await page.getByTestId("role-demo-readonly").waitFor();
  assert(!page.url().includes("code="), `${tag}: the one-time code is removed from the address bar`);

  // Roles for the developers group
  const roles = await page.locator("[data-testid^=role-]").count();
  assert(roles === 3, `${tag}: developers see 3 roles (got ${roles})`);
  await page.screenshot({ path: join(shots, `3-roles-${tag}.png`), fullPage: true });

  // Assume the dev role for 30 minutes
  await page.getByRole("radio", { name: "30 min" }).click();
  await page.getByTestId("role-demo-dev").getByRole("button", { name: "Assume" }).click();
  await page.getByTestId("exports").waitFor();
  const c1 = await page.getByTestId("countdown").textContent();
  assert(/^(29:5\d|30:00)$/.test(c1), `${tag}: countdown starts near 30:00 (${c1})`);
  await page.waitForTimeout(2200);
  const c2 = await page.getByTestId("countdown").textContent();
  assert(c2 !== c1, `${tag}: countdown ticks (${c1} -> ${c2})`);
  const shown = await page.getByTestId("exports").textContent();
  assert(shown.includes("AWS_SECRET_ACCESS_KEY=mock••") && !/mockSecret[a-z0-9]{6}/.test(shown), `${tag}: the secret is masked on screen`);

  // Copy exports: the clipboard gets the real values
  await page.getByTestId("copy-exports").click();
  const clip = await page.evaluate(() => navigator.clipboard.readText());
  assert(clip.includes("export AWS_SESSION_TOKEN=") && /AWS_SECRET_ACCESS_KEY=mockSecret/.test(clip) && clip.includes("AWSR_ENV=dev"), `${tag}: copy puts the full exports on the clipboard`);
  await page.evaluate(() => navigator.clipboard.writeText(""));
  await page.getByTestId("copy-exports-inline").click();
  const clip2 = await page.evaluate(() => navigator.clipboard.readText());
  assert(clip2 === clip && (await page.getByTestId("copy-exports-inline").textContent()) === "Copied", `${tag}: the Copy button on the exports box copies the same and says Copied`);

  // Who am I
  await page.getByTestId("who-am-i").click();
  const who = await page.getByTestId("whoami").textContent();
  assert(who.includes("gazeek-role-switcher-test") && who.includes("developers") && who.includes("assumed-role/gazeek-dev-role-switcher-demo-dev/"), `${tag}: who am I shows user, groups and the assumed role`);
  await page.screenshot({ path: join(shots, `4-assumed-dev-${tag}.png`), fullPage: true });

  // Theme: the device says dark, so the page starts dark; the sun switches to light, the moon back
  const themeNow = () => page.evaluate(() => document.documentElement.dataset.theme);
  assert((await themeNow()) === "dark", `${tag}: follows the device's dark setting`);
  await page.getByTestId("theme-toggle").click();
  const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  assert((await themeNow()) === "light" && bg === "rgb(244, 246, 251)" && (await page.getByTestId("theme-toggle").getAttribute("aria-label")) === "Switch to dark theme", `${tag}: the sun switches to the light theme (${bg})`);
  await page.screenshot({ path: join(shots, `6-light-dev-${tag}.png`), fullPage: true });
  await page.getByTestId("theme-toggle").click();
  assert((await themeNow()) === "dark", `${tag}: the moon switches back to dark`);

  // Open console: a new tab goes to the federation login URL the API returned
  const [popup] = await Promise.all([ctx.waitForEvent("page"), page.getByTestId("open-console").click()]);
  await popup.waitForURL(/signin\.aws\.amazon\.com\/federation\?Action=login/, { timeout: 10000 }).catch(() => {});
  assert(popup.url().startsWith("https://signin.aws.amazon.com/federation?Action=login"), `${tag}: open console goes to the sign-in link`);
  await popup.close();

  // Production shows red
  await page.getByTestId("role-prod-readonly").getByRole("button", { name: "Assume" }).click();
  await page.locator(".session.is-prod").waitFor();
  assert(await page.locator(".prod-warn").isVisible(), `${tag}: production session is red with a warning`);
  await page.screenshot({ path: join(shots, `5-assumed-prod-${tag}.png`), fullPage: true });

  // Sign out
  await page.getByTestId("sign-out").click();
  await page.getByTestId("sign-in").waitFor();
  const left = await page.evaluate(() => Object.keys(sessionStorage).filter((k) => k.startsWith("awsr-portal-tokens")));
  assert(left.length === 0, `${tag}: sign out clears the tokens`);

  // A readonly user sees one role
  await page.getByTestId("sign-in").click();
  await page.locator("select[name=groups]").selectOption("readonly");
  await page.getByTestId("mock-submit").click();
  await page.getByTestId("role-demo-readonly").waitFor();
  assert((await page.locator("[data-testid^=role-]").count()) === 1, `${tag}: readonly sees only the read-only role`);

  // A chosen theme is kept after a reload, whatever the device says
  await page.getByTestId("theme-toggle").click();
  await page.reload();
  await page.getByTestId("theme-toggle").waitFor();
  assert((await themeNow()) === "light", `${tag}: the chosen theme survives a reload`);
  await page.getByTestId("role-demo-readonly").waitFor();
  await page.screenshot({ path: join(shots, `7-light-roles-${tag}.png`), fullPage: true });

  assert(errors.length === 0, `${tag}: no page errors ${errors.join("; ")}`);
  await ctx.close();
}

const server = await startServer();
let code = 0;
try {
  const browser = await chromium.launch();
  try {
    await flow(browser, 1280, 860, "1280");
    await flow(browser, 390, 844, "390");
  } finally {
    await browser.close();
  }
  console.log(`screenshots in ${shots}`);
} catch (e) {
  console.error(e.message);
  code = 1;
} finally {
  try {
    process.kill(-server.pid, "SIGTERM");
  } catch {}
}
process.exit(code);
