/* global document, window, PageTransitionEvent, getComputedStyle, performance */
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { clearTimeout, setTimeout } from "node:timers";
import { chromium, firefox, webkit } from "playwright-core";

const [origin, selected = "chromium,firefox,webkit"] = process.argv.slice(2);
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const engines = { chromium, firefox, webkit };
const accounts = { a: "admin-a", b: "admin-b" };
const fixture = number => `00000000-0000-0000-0000-${number.toString(16).padStart(12, "0")}`;
const inbox = "/staff/shop-a/inbox";
const detail = id => `${inbox}/${id}`;
const api = path => `${origin}/api/v1${path}`;
const button = (page, name) => page.getByRole("button", { name, exact: true });
const heading = (page, name) => page.getByRole("heading", { name, exact: true });
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const secret = chunks.join("").trim();
assert.ok(secret.length >= 15, "Synthetic password required");

async function login(page, account) {
  await page.getByLabel("Email address").fill(`${account}@flowdesk.test`);
  await page.getByLabel("Password", { exact: true }).fill(secret);
  await button(page, "Sign in").click();
}

async function tabTo(page, control, key = "Tab") {
  const visited = new Set();
  for (let count = 0; count < 60; count++) {
    const active = await control.evaluate(node => {
      const current = document.activeElement;
      return current === node ? null : `${current?.tagName}:${current?.id || current?.getAttribute("aria-label") || current?.getAttribute("class") || ""}`;
    });
    if (active === null) return;
    visited.add(active);
    await page.keyboard.press(key);
  }
  assert.fail(`A required control was unreachable by Tab. Focus visited ${[...visited].join(", ")}`);
}

async function enter(page, label, value) {
  await tabTo(page, page.getByLabel(label, { exact: true }));
  await page.keyboard.insertText(value);
}

function ratio(first, second) {
  const luminance = color => color.match(/\d+/g).slice(0, 3).map(Number)
    .map(value => value / 255).map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
    .reduce((sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i], 0);
  const levels = [luminance(first), luminance(second)].sort((a, b) => b - a);
  return Math.round((levels[0] + 0.05) / (levels[1] + 0.05) * 100) / 100;
}

async function contrast(locator, property = "color") {
  const [ink, surface] = await locator.evaluate((node, property) => {
    const style = getComputedStyle(node);
    return [style[property], style.backgroundColor];
  }, property);
  return ratio(ink, surface);
}

async function basic(page, name) {
  const subject = `Synthetic cross-browser inquiry ${name} ${randomUUID().slice(0, 8)}`;
  const note = `Local keyboard note ${name}`;
  const publicPage = await page.context().newPage();
  publicPage.setDefaultTimeout(10_000);
  try {
    await publicPage.goto(origin + "/support/shop-a");
    await heading(publicPage, "Submit a support request").waitFor();
    await enter(publicPage, "Contact email", "cross-browser@example.test");
    await enter(publicPage, "Order number (optional)", "SIM-1001");
    await enter(publicPage, "Subject", subject);
    await enter(publicPage, "How can we help?", "Synthetic delivery inquiry.");
    await tabTo(publicPage, button(publicPage, "Submit request"));
    await publicPage.keyboard.press("Enter");
    await publicPage.getByRole("status").filter({ hasText: /request received/i }).waitFor();
  } finally { await publicPage.close(); }
  const navigation = await page.goto(origin + "/staff");
  assert.match(navigation.headers()["cache-control"], /\bno-store\b/);
  assert.equal(navigation.headers()["x-content-type-options"], "nosniff");
  assert.equal(navigation.headers()["referrer-policy"], "same-origin");
  assert.equal(navigation.headers()["x-frame-options"], "DENY");
  assert.match(navigation.headers()["content-security-policy"], /frame-ancestors 'none'/);
  const signIn = button(page, "Sign in");
  const contrastResults = {
    primary: await contrast(signIn),
    inputBorder: await contrast(page.getByLabel("Email address"), "borderColor"),
  };
  await signIn.hover();
  contrastResults.primaryHover = await contrast(signIn);
  await page.mouse.move(0, 0);
  assert.ok(contrastResults.primary >= 4.5 && contrastResults.primaryHover >= 4.5 && contrastResults.inputBorder >= 3);
  await enter(page, "Email address", `${accounts.a}@flowdesk.test`);
  await enter(page, "Password", secret);
  await tabTo(page, signIn);
  const focus = await signIn.evaluate(node => {
    const style = getComputedStyle(node);
    return { width: parseFloat(style.outlineWidth), style: style.outlineStyle };
  });
  assert.ok(focus.width >= 2 && focus.style !== "none");
  await page.keyboard.press("Enter");
  await heading(page, "Choose a workspace").waitFor();
  await tabTo(page, page.getByLabel("Organization", { exact: true }));
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await heading(page, "Inbox").waitFor();
  const entry = page.getByRole("link", { name: new RegExp(subject) });
  if (name === "webkit") await entry.click();
  else {
    await tabTo(page, entry);
    await page.keyboard.press("Enter");
  }
  await heading(page, subject).waitFor();
  const ticketId = new URL(page.url()).pathname.split("/").at(-1);
  const status = page.getByLabel("Status", { exact: true }).last();
  await tabTo(page, status);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await tabTo(page, button(page, "Save status"));
  await page.keyboard.press("Enter");
  await page.getByText("Revision 2", { exact: true }).waitFor();
  const workspace = page.getByRole("region", { name: "Ticket workspace" });
  const pending = workspace.getByText("Pending", { exact: true });
  contrastResults.pending = await contrast(pending);
  const selectedTab = button(page, "Conversation");
  contrastResults.selected = await contrast(selectedTab);
  assert.ok(contrastResults.pending >= 4.5 && contrastResults.selected >= 4.5);
  await tabTo(page, button(page, "Internal notes"), "Shift+Tab");
  await page.keyboard.press("Enter");
  await enter(page, "Add an internal note", note);
  await tabTo(page, button(page, "Add internal note"));
  await page.keyboard.press("Enter");
  const savedNotice = page.getByRole("status").filter({ hasText: "Internal note saved." });
  await savedNotice.waitFor();
  await page.getByText(note, { exact: true }).waitFor();
  contrastResults.success = await contrast(savedNotice);
  assert.ok(contrastResults.success >= 4.5);
  const addNote = button(page, "Add internal note");
  assert.ok(await addNote.isDisabled());
  contrastResults.disabledOpacity = await addNote.evaluate(node => Number(getComputedStyle(node).opacity));
  for (const width of [720, 360]) {
    await page.setViewportSize({ width, height: 820 });
    const reflow = await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      viewport: window.innerWidth,
      reduced: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    }));
    assert.ok(reflow.width <= reflow.viewport && reflow.reduced);
  }
  const control = await addNote.boundingBox();
  assert.ok(control && control.width >= 24 && control.height >= 24);
  const statusRead = await page.request.get(api(`/orgs/shop-a/tickets/${ticketId}`));
  assert.equal(statusRead.status(), 200);
  assert.equal((await statusRead.json()).status, "pending");
  await tabTo(page, button(page, "Sign out"), "Shift+Tab");
  await page.keyboard.press("Enter");
  await heading(page, "Staff sign-in").waitFor();
  assert.equal(await page.getByText(subject, { exact: true }).count(), 0);
  return { checks: "intake, sign-in, organization, ticket, update, note, 720/360 px reflow, sign-out, private headers",
    keyboard: name === "webkit" ? "forms and actions, pointer opening the ticket link" : "complete journey",
    contrast: contrastResults };
}

function barrier() {
  const gate = Promise.withResolvers();
  const timer = setTimeout(() => gate.resolve(false), 9000);
  return {
    async wait() { assert.equal(await gate.promise, true, "Timed out waiting for a controlled response"); },
    release() { clearTimeout(timer); gate.resolve(true); },
  };
}

async function createTicket(page, subject) {
  const session = await page.request.get(api("/auth/session"));
  const { csrf_token } = await session.json();
  const response = await page.request.post(api("/orgs/shop-a/tickets"), {
    headers: { Origin: origin, "X-CSRF-Token": csrf_token }, data: { subject },
  });
  assert.equal(response.status(), 201);
  return (await response.json()).id;
}

async function readRace(page, { delayed, oldView, newView, oldTitle, newTitle }) {
  const captured = barrier(), release = barrier(), delivered = barrier();
  await page.route(api(delayed), async route => {
    try {
      const response = await route.fetch();
      assert.equal(response.status(), 200);
      captured.release();
      await release.wait();
      await route.fulfill({ response }).catch(() => undefined);
    } finally { delivered.release(); }
  }, { times: 1 });
  try {
    await page.evaluate(path => window.history.pushState(null, "", path), oldView);
    await captured.wait();
    await page.evaluate(path => window.history.pushState(null, "", path), newView);
    await heading(page, newTitle).waitFor();
    release.release();
    await delivered.wait();
    assert.equal(await heading(page, oldTitle).count(), 0);
    await page.goBack();
    await heading(page, oldTitle).waitFor();
    await page.goForward();
    await heading(page, newTitle).waitFor();
    assert.equal(await heading(page, oldTitle).count(), 0);
  } finally {
    release.release();
    captured.release();
    delivered.release();
  }
}

async function createRace(page, target) {
  const captured = barrier(), release = barrier(), delivered = barrier();
  let created;
  await page.goto(origin + inbox);
  await button(page, "New ticket").click();
  const dialog = page.getByRole("dialog", { name: "New ticket" });
  const subject = "Synthetic creation while navigating";
  await dialog.getByLabel("Subject").fill(subject);
  await page.route(api("/orgs/shop-a/tickets"), async route => {
    try {
      const response = await route.fetch();
      assert.equal(response.status(), 201);
      created = (await response.json()).id;
      captured.release();
      await release.wait();
      await route.fulfill({ response }).catch(() => undefined);
    } finally { delivered.release(); }
  }, { times: 1 });
  try {
    await button(page, "Create ticket").click();
    await captured.wait();
    await page.evaluate(path => window.history.pushState(null, "", path), detail(target));
    await heading(page, "Synthetic second navigation ticket").waitFor();
    release.release();
    await delivered.wait();
    assert.equal(new URL(page.url()).pathname, detail(target));
    assert.equal(await dialog.count(), 0);
    assert.equal(await heading(page, subject).count(), 0);
    const saved = await page.request.get(api(`/orgs/shop-a/tickets/${created}`));
    assert.equal(saved.status(), 200);
    assert.equal((await saved.json()).subject, subject);
  } finally {
    captured.release();
    release.release();
    delivered.release();
  }
}

async function collectLatency(sample, count, warmups) {
  const durations = [];
  for (let i = 0; i < warmups + count; i++) {
    const started = performance.now();
    await sample();
    if (i >= warmups) durations.push(performance.now() - started);
  }
  durations.sort((a, b) => a - b);
  const median = (durations[Math.floor((count - 1) / 2)] + durations[Math.floor(count / 2)]) / 2;
  return { n: count, warmups, median_ms: Math.round(median),
    p95_ms: Math.round(durations[Math.ceil(count * 0.95) - 1]) };
}

async function isolation(page) {
  await page.goto(origin + inbox);
  await login(page, accounts.a);
  await heading(page, "Synthetic shop A").waitFor();
  const first = await createTicket(page, "Synthetic first navigation ticket");
  const second = await createTicket(page, "Synthetic second navigation ticket");
  await readRace(page, { delayed: `/orgs/shop-a/tickets/${first}`, oldView: detail(first), newView: detail(second),
    oldTitle: "Synthetic first navigation ticket", newTitle: "Synthetic second navigation ticket" });
  await readRace(page, { delayed: `/orgs/shop-a/customers/${fixture(1000)}`,
    oldView: `/staff/shop-a/customers/${fixture(1000)}`, newView: `/staff/shop-a/customers/${fixture(1001)}`,
    oldTitle: "Demo customer A01", newTitle: "Demo customer A02" });
  await readRace(page, { delayed: `/orgs/shop-a/orders/${fixture(2000)}`,
    oldView: `/staff/shop-a/orders/${fixture(2000)}`, newView: `/staff/shop-a/orders/${fixture(2001)}`,
    oldTitle: "SIM-1000", newTitle: "SIM-1001" });
  await createRace(page, second);
  const performance = {};
  for (const [label, path] of Object.entries({
    session: "/auth/session", tickets: "/orgs/shop-a/tickets?limit=10",
    ticket: `/orgs/shop-a/tickets/${second}`, customers: "/orgs/shop-a/customers?email=ambiguous%40shop-a.example",
    order: `/orgs/shop-a/orders/${fixture(2000)}`,
  })) performance[label] = await collectLatency(async () => {
    const response = await page.request.get(api(path));
    assert.equal(response.status(), 200);
    await response.body();
  }, 12, 3);
  performance.inboxNavigation = await collectLatency(async () => {
    await page.goto(origin + inbox);
    await heading(page, "Inbox").waitFor();
    await page.getByRole("link", { name: /Synthetic second navigation ticket/ }).waitFor();
  }, 8, 2);
  const intakeKey = randomUUID();
  performance.intakeReplay = await collectLatency(async () => {
    const response = await page.request.post(api("/intake/shop-a"), {
      headers: { Origin: origin, "Idempotency-Key": intakeKey },
      data: { email: "qualification@example.test", subject: "Synthetic latency probe", message: "Same-key replay." },
    });
    assert.equal(response.status(), 200);
    assert.deepEqual(await response.json(), { status: "accepted" });
  }, 6, 2);

  const received = barrier(), release = barrier(), delivered = barrier();
  await page.route(api(`/orgs/shop-a/tickets/${first}`), async route => {
    try {
      const response = await route.fetch();
      assert.equal(response.status(), 200);
      received.release();
      await release.wait();
      await route.fulfill({ response }).catch(() => undefined);
    } finally { delivered.release(); }
  }, { times: 1 });
  const twin = await page.context().newPage();
  const restored = await page.context().newPage();
  let backForwardCache;
  try {
    await restored.addInitScript(() => {
      window.addEventListener("pageshow", event => {
        document.documentElement.dataset.qualificationPageshow = String(event.persisted);
      });
    });
    await restored.goto(origin + detail(second));
    await heading(restored, "Synthetic second navigation ticket").waitFor();
    await restored.goto(origin + "/system/status");
    await twin.goto(origin + inbox);
    await heading(twin, "Synthetic shop A").waitFor();
    await page.evaluate(path => window.history.pushState(null, "", path), detail(first));
    await received.wait();
    await button(twin, "Sign out").click();
    await heading(twin, "Staff sign-in").waitFor();
    await heading(page, "Staff sign-in").waitFor();
    await login(twin, accounts.b);
    await heading(twin, "Choose a workspace").waitFor();
    await page.getByText("Organization unavailable.", { exact: true }).waitFor();
    release.release();
    await delivered.wait();
    await page.evaluate(() => {
      window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
    });
    assert.equal(await page.locator(".fd-private").isVisible(), false);
    await page.evaluate(() => {
      window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    });
    await page.getByText("Organization unavailable.", { exact: true }).waitFor();
    assert.equal(await heading(page, "Synthetic first navigation ticket").count(), 0);
    assert.equal((await page.request.get(api(`/orgs/shop-a/tickets/${first}`))).status(), 404);
    await restored.goBack({ waitUntil: "commit" });
    await restored.getByText("Organization unavailable.", { exact: true }).waitFor();
    assert.equal(await heading(restored, "Synthetic second navigation ticket").count(), 0);
    backForwardCache = await restored.evaluate(() => document.documentElement.dataset.qualificationPageshow === "true");
  } finally {
    release.release();
    received.release();
    delivered.release();
    await twin.close();
    await restored.close();
  }
  return { performance, backForwardCache };
}

const evidence = [];
for (const name of selected.split(",")) {
  const engine = engines[name];
  assert.ok(engine, "Unknown qualification browser");
  const options = name === "chromium" ?
    { executablePath: process.env.FLOWDESK_BROWSER_PATH || undefined, ignoreDefaultArgs: ["--disable-back-forward-cache"] } : {};
  const browser = await engine.launch(options);
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    page.setDefaultTimeout(10_000);
    const outcome = await basic(page, name);
    const isolationEvidence = name === "chromium" ? await isolation(page) : undefined;
    evidence.push({ engine: name, version: browser.version(), widths: [1440, 720, 360], outcome, ...isolationEvidence,
      isolation: name === "chromium" ? "delayed ticket, customer and order reads, late creation, real history, cross-tab rotation and persisted lifecycle branch" : undefined });
  } catch (reason) {
    throw new Error(`Qualification failed on ${name}`, { cause: reason });
  } finally { await browser.close(); }
}
console.log(JSON.stringify(evidence));
