import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const [base, screenshot] = process.argv.slice(2);
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(base)) throw new Error("Identity smoke requires loopback.");
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const password = chunks.join("").trim();
if (password.length < 15) throw new Error("Missing synthetic password.");

const browser = await chromium.launch({
  executablePath: process.env.FLOWDESK_BROWSER_PATH || undefined,
  headless: true,
});
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 780 } });
  await page.goto(base + "/staff");
  const email = page.getByLabel("Email address");
  await email.waitFor();
  await email.focus();
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement?.id), "password");
  const signIn = async (account, secret) => {
    await email.fill(account + "@flowdesk.test");
    await page.getByLabel("Password").fill(secret);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
  };
  await signIn("shared", "synthetic-incorrect");
  await page.getByRole("alert").filter({ hasText: "Unable to sign in" }).waitFor();
  await signIn("shared", password);
  const picker = page.getByLabel("Organization", { exact: true });
  await picker.selectOption("shop-a");
  await page.getByRole("heading", { name: "Synthetic shop A" }).waitFor();
  await page.getByText("Organization administrator", { exact: true }).waitFor();
  await picker.selectOption("shop-b");
  await page.getByRole("heading", { name: "Synthetic shop B" }).waitFor();
  await page.getByText("Support agent", { exact: true }).waitFor();
  assert.equal(await page.getByRole("heading", { name: "Synthetic shop A" }).count(), 0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
  assert.deepEqual(await page.evaluate(() => [
    localStorage.length, sessionStorage.length, document.cookie.includes("flowdesk_dev="),
  ]), [0, 0, false]);
  if (screenshot) await page.screenshot({ path: screenshot });

  await page.getByRole("button", { name: "Sign out" }).click();
  await email.waitFor();
  await page.goto(base + "/staff?org=shop-b");
  await email.waitFor();
  await signIn("agent-a", password);
  await page.getByRole("alert").filter({ hasText: "Organization unavailable" }).waitFor();
  assert.equal(await page.getByRole("heading", { name: "Synthetic shop B" }).count(), 0);
  assert.equal(await page.locator("select option").filter({ hasText: "Synthetic shop B" }).count(), 0);
  await page.getByRole("button", { name: "Sign out" }).click();
  await email.waitFor();
  await page.reload();
  await email.waitFor();
  console.log(JSON.stringify({
    browser: browser.version(), login: true, organization_switch: true, cross_tenant_denial: true,
    logout: true, mobile: true, keyboard: true, storage_empty: true, invalid_login_message: true,
  }));
} finally {
  await browser.close();
}
