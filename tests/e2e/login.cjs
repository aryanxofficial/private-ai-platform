// Browser end-to-end check (M1): real PKCE login through Keycloak, then a permitted data
// tool rendered as a table, and a denied role seeing no tools.
// Usage: node tests/e2e/login.cjs   (stack running; dev users in var/keycloak/users.json)
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

// The gateway's certificate comes from its private local CA (D16), which this throwaway
// browser profile doesn't trust; the integration tests check the certificate itself.
const CTX = { ignoreHTTPSErrors: true };
const BASE = process.env.BYON_BASE_URL ?? "https://localhost:8443";
const users = JSON.parse(readFileSync(path.join(__dirname, "../../var/keycloak/users.json"), "utf8"));

async function signIn(page, username) {
  await page.goto(BASE);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/auth\/realms\/byon-dev\//);
  await page.fill("#username", username);
  await page.fill("#password", users[username]);
  await page.click("#kc-login");
  await page.waitForURL(`${BASE}/`);
  // first(): the admin panel can also list the user name in audit rows.
  await page.getByText(username, { exact: true }).first().waitFor();
}

function check(condition, message) {
  if (!condition) throw new Error(`E2E failed: ${message}`);
  console.log(`ok  ${message}`);
}

(async () => {
  const browser = await chromium.launch(
    process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {},
  );
  try {
    const ctx = await browser.newContext(CTX);
    const page = await ctx.newPage();
    const violations = [];
    page.on("console", (msg) => msg.text().includes("Content Security Policy") && violations.push(msg.text()));

    await signIn(page, "sales.d03");
    check(await page.getByText("sales_consultant").isVisible(), "sales.d03 signed in with the sales_consultant role");
    check(await page.getByText("dealership_id: D03").isVisible(), "dealership scope shown from the token");

    await page.selectOption("label:has-text('tool') select", "inventory.search_vehicles");
  await page.selectOption("label:has-text('body type') select", "SUV");
    await page.fill("label:has-text('max price inr') input", "1500000");
    await page.getByRole("button", { name: "Run" }).click();
    await page.locator("table tbody tr").first().waitFor();
    const rows = await page.locator("table tbody tr").count();
    check(rows > 0, `SUV search rendered ${rows} rows from data`);

    const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }));
    check(!stored.includes("eyJ"), "no tokens in localStorage");
    check(violations.length === 0, "no CSP violations");

    await ctx.clearCookies();
    const adminCtx = await browser.newContext(CTX);
    const adminPage = await adminCtx.newPage();
    await signIn(adminPage, "admin");
    check(
      await adminPage.getByText("No data tools are available for your role.").isVisible(),
      "platform admin sees no business data tools",
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
