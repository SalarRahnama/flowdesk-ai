import { chromium } from "playwright-core";

const [base, expectedDatabase, expectedRedis] = process.argv.slice(2);
const url = new URL(base);
if (url.hostname !== "127.0.0.1" || url.protocol !== "http:") {
  throw new Error("Browser smoke requires a loopback FlowDesk URL.");
}
const expectedStatus = expectedDatabase === "available" && expectedRedis === "available" ? 200 : 503;
const browser = await chromium.launch({
  executablePath: process.env.FLOWDESK_BROWSER_PATH || undefined,
  headless: true,
});
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 760 } });
  const proxied = page.waitForResponse(
    (response) => response.url() === new URL("/api/health/ready", url).href,
    { timeout: 15_000 },
  );
  const navigation = await page.goto(url.href, { timeout: 15_000 });
  const ready = await proxied;
  const evidence = await ready.json();
  if (
    !navigation?.ok() ||
    ready.status() !== expectedStatus ||
    evidence.database !== expectedDatabase ||
    evidence.redis !== expectedRedis
  ) {
    throw new Error("Browser did not observe the expected real upstream state.");
  }
  const heading = expectedStatus === 200 ? "All dependencies available" : "Service degraded";
  await page.getByRole("status").filter({ hasText: heading }).waitFor({ timeout: 10_000 });
  await page.locator("time[datetime]").waitFor({ timeout: 10_000 });
  for (const [label, expected] of [["PostgreSQL", expectedDatabase], ["Redis", expectedRedis]]) {
    const row = page.locator(".row").filter({ has: page.getByText(label, { exact: true }) });
    await row.locator(`[data-state="${expected}"]`).waitFor({ timeout: 10_000 });
  }
  if (!(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))) {
    throw new Error("Status page has horizontal overflow at the mobile test width.");
  }
  console.log(JSON.stringify({ browser: browser.version(), ready: ready.status(), heading, ...evidence }));
} finally {
  await browser.close();
}
