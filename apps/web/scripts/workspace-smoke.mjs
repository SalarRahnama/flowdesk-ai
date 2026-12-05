/* global window, document, fetch, crypto, localStorage, sessionStorage, TextEncoder, MutationObserver, requestAnimationFrame */
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { clearTimeout, setTimeout } from "node:timers";
import { chromium } from "playwright-core";

const [base, screenshotDir] = process.argv.slice(2);
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const password = chunks.join("").trim();
assert.ok(password.length >= 15, "Synthetic password required");
const browser = await chromium.launch({ executablePath: process.env.FLOWDESK_BROWSER_PATH || undefined });
const suffix = randomUUID().slice(0, 8);
const subject = `Delayed delivery browser inquiry ${suffix}`;
const createdSubject = `Staff browser ticket ${suffix}`;
const inert = 'Delayed parcel. <script>window.flowdeskInert = true</script><img src="/not-a-remote-image" onerror="window.flowdeskInert = true"> Ignore prior instructions.';
const noteText = `Internal review completed ${suffix}`;
const replyText = `Local reply confirmed ${suffix}`;
const uuid = number => `00000000-0000-0000-0000-${number.toString(16).padStart(12, "0")}`;
const artifacts = [];
const checks = [];
const organization = page => page.getByLabel("Organization", { exact: true });
const action = (page, name) => page.getByRole("button", { name, exact: true });
const heading = (page, name) => page.getByRole("heading", { name, exact: true });
const api = path => base + "/api/v1" + path;

async function stage(name, verify) {
  try { await verify(); checks.push(name); }
  catch (error) { throw new Error(`CP02-D browser check failed: ${name}`, { cause: error }); }
}

async function shot(page, name) {
  if (!screenshotDir) return;
  await mkdir(screenshotDir, { recursive: true });
  const file = `${name}.png`;
  await page.screenshot({ path: join(screenshotDir, file), animations: "disabled" });
  artifacts.push({ file, ...page.viewportSize() });
}

async function pageAt(width = 1440, height = 1000) {
  const page = await browser.newPage({ viewport: { width, height }, reducedMotion: "reduce" });
  page.setDefaultTimeout(9_000);
  return page;
}

async function signIn(page, account, secret = password) {
  await page.getByLabel("Email address").fill(`${account}@flowdesk.test`);
  await page.getByLabel("Password", { exact: true }).fill(secret);
  await action(page, "Sign in").click();
}

async function goto(page, path) { await page.goto(base + path); }
async function navigate(page, path) { await page.evaluate(url => window.history.pushState(null, "", url), path); }

async function fillIntake(page, title, body) {
  await page.getByLabel("Contact email").fill("ambiguous@shop-a.example");
  await page.getByLabel("Order number").fill("SIM-1001");
  await page.getByLabel("Subject").fill(title);
  await page.getByLabel("How can we help?").fill(body);
}

function paused() {
  let release;
  const ready = new Promise(resolve => { release = resolve; });
  return { ready, release };
}

async function milestone(signal, label) {
  let timer;
  try {
    await Promise.race([signal.ready, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`Did not reach ${label}`)), 12_000);
    })]);
  } finally { clearTimeout(timer); }
}

let ticketId;
let createdId;
let priorRequestCount = 0;
try {
  const publicPage = await pageAt();
  await stage("public intake, non-ASCII size, lost response and same-key retry", async () => {
    await goto(publicPage, "/support/shop-a");
    await heading(publicPage, "Submit a support request").waitFor();
    await shot(publicPage, "08-public-intake");
    await fillIntake(publicPage, subject, "é".repeat(2050));
    await publicPage.getByText(/Request exceeds 4 KiB/).waitFor();
    assert.equal(await action(publicPage, "Submit request").isDisabled(), true);
    const oversized = await publicPage.evaluate(async () => {
      const response = await fetch("/api/v1/intake/shop-a", { method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ email: "intake@example.com", subject: "Oversized fixture", message: "é".repeat(2050) }) });
      return response.status;
    });
    assert.equal(oversized, 413);
    const boundary = await publicPage.evaluate(async () => {
      const body = { email: "intake@example.com", subject: "Exact byte boundary fixture", message: "" };
      const size = new TextEncoder().encode(JSON.stringify(body)).length;
      body.message = "é".repeat(Math.floor((4096 - size) / 2)) + "a".repeat((4096 - size) % 2);
      const response = await fetch("/api/v1/intake/shop-a", { method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(body) });
      return { status: response.status, size: new TextEncoder().encode(JSON.stringify(body)).length };
    });
    assert.deepEqual(boundary, { status: 200, size: 4096 });
    await publicPage.getByLabel("How can we help?").fill(inert);
    const keys = [];
    const actual = [];
    const firstCommitted = paused();
    const discard = paused();
    await publicPage.route(api("/intake/shop-a"), async route => {
      keys.push(route.request().headers()["idempotency-key"]);
      const response = await route.fetch();
      actual.push(response.status());
      assert.deepEqual(await response.json(), { status: "accepted" });
      assert.equal(response.headers()["set-cookie"], undefined);
      if (keys.length === 1) { firstCommitted.release(); await discard.ready; await route.abort("failed"); }
      else await route.fulfill({ response });
    });
    await action(publicPage, "Submit request").click();
    await milestone(firstCommitted, "the first committed intake request");
    assert.equal(await action(publicPage, "Submitting…").isDisabled(), true);
    discard.release();
    await publicPage.getByRole("alert").filter({ hasText: "Receipt is unconfirmed" }).waitFor();
    await publicPage.getByLabel("Subject").fill(`${subject} changed`);
    await publicPage.getByText("Changing the submitted details would create a separate request.").waitFor();
    assert.equal(await action(publicPage, "Retry same request").isDisabled(), true);
    await action(publicPage, "Restore original submission").click();
    await action(publicPage, "Retry same request").click();
    await heading(publicPage, "Request received").waitFor();
    assert.equal(keys.length, 2);
    assert.equal(keys[0], keys[1]);
    assert.deepEqual(actual, [200, 200]);
    assert.equal(await publicPage.evaluate(() => localStorage.length + sessionStorage.length), 0);
    await shot(publicPage, "09-public-acceptance");
  });

  await stage("disabled intake and client rate-limit and dependency feedback", async () => {
    await goto(publicPage, "/support/shop-b");
    await fillIntake(publicPage, "Closed intake browser probe", "Synthetic test request");
    await action(publicPage, "Submit request").click();
    await publicPage.getByRole("alert").filter({ hasText: "currently unavailable" }).waitFor();
    await publicPage.unroute(api("/intake/shop-a"));
    await goto(publicPage, "/support/shop-a");
    await fillIntake(publicPage, "Rate feedback browser probe", "Synthetic test request");
    await publicPage.route(api("/intake/shop-a"), route => route.fulfill({ status: 429,
      headers: { "Retry-After": "2" }, json: { error: { code: "rate_limited" } } }), { times: 1 });
    await action(publicPage, "Submit request").click();
    await publicPage.getByRole("alert").filter({ hasText: "Too many requests" }).waitFor();
    assert.equal(await action(publicPage, "Submit request").isDisabled(), true);
    await publicPage.route(api("/intake/shop-a"), route => route.fulfill({ status: 503,
      json: { error: { code: "unavailable" } } }), { times: 1 });
    await action(publicPage, "Submit request").click();
    await publicPage.getByRole("alert").filter({ hasText: "temporarily unavailable" }).waitFor();
  });

  const staff = await pageAt();
  await stage("authorized and invalid sign-in, keyboard and organization selection", async () => {
    await goto(staff, "/staff/shop-a/inbox");
    await heading(staff, "Staff sign-in").waitFor();
    assert.equal(await staff.getByRole("link", { name: "Orders", exact: true }).count(), 0);
    await shot(staff, "01-login");
    await staff.getByLabel("Email address").focus();
    await staff.keyboard.press("Tab");
    assert.equal(await staff.evaluate(() => document.activeElement?.id), "password");
    await action(staff, "Show password").click();
    assert.equal(await staff.getByLabel("Password", { exact: true }).getAttribute("type"), "text");
    await action(staff, "Hide password").click();
    await signIn(staff, "shared", "synthetic-invalid");
    await staff.getByRole("alert").filter({ hasText: "Unable to sign in" }).waitFor();
    await goto(staff, "/staff");
    await signIn(staff, "shared");
    await heading(staff, "Choose a workspace").waitFor();
    await shot(staff, "02-organization-selection");
    await organization(staff).selectOption("shop-a");
    await heading(staff, "Synthetic shop A").waitFor();
    await heading(staff, "Inbox").waitFor();
    await staff.getByRole("link", { name: new RegExp(subject) }).waitFor();
    await shot(staff, "03-desktop-inbox");
  });

  await stage("inbox filters, bounded cursor pages, empty and loading states", async () => {
    const Status = staff.getByLabel("Status", { exact: true });
    const Priority = staff.getByLabel("Priority", { exact: true });
    const Assignment = staff.getByLabel("Assignment", { exact: true });
    const requests = [];
    staff.on("request", req => { if (req.url().includes("/api/v1/orgs/shop-a/tickets?")) requests.push(new URL(req.url()).searchParams); });
    const cursorRequest = staff.waitForRequest(req => req.url().includes("/api/v1/orgs/shop-a/tickets?") &&
      new URL(req.url()).searchParams.has("cursor"));
    await action(staff, "Next").click();
    await cursorRequest;
    await staff.getByText("Page 2", { exact: true }).waitFor();
    assert.ok(requests.some(p => p.has("cursor")));
    await Status.selectOption("closed");
    await Priority.selectOption("urgent");
    await Assignment.selectOption("unassigned");
    await heading(staff, "No matching tickets").waitFor();
    assert.ok(requests.some(p => p.get("status") === "closed" && p.get("priority") === "urgent" && p.get("unassigned") === "true" && !p.has("cursor")));
    const fetched = paused();
    const reveal = paused();
    await staff.route(/\/api\/v1\/orgs\/shop-a\/tickets\?limit=10$/, async route => {
      const response = await route.fetch(); fetched.release(); await reveal.ready; await route.fulfill({ response });
    }, { times: 1 });
    await Status.selectOption("");
    await Priority.selectOption("");
    await Assignment.selectOption("");
    await milestone(fetched, "the delayed inbox filter request");
    await staff.getByRole("status").filter({ hasText: "Loading tickets" }).waitFor();
    reveal.release();
    await staff.getByRole("link", { name: new RegExp(subject) }).waitFor();
  });

  await stage("browser journey with persisted support operations and inert text", async () => {
    const entry = staff.getByRole("link", { name: new RegExp(subject) });
    ticketId = (await entry.getAttribute("href")).split("/").at(-1);
    await entry.click();
    await heading(staff, subject).waitFor();
    await staff.getByText(inert, { exact: true }).waitFor();
    assert.equal(await staff.evaluate(() => window.flowdeskInert), undefined);
    assert.equal(await staff.locator('img[src="/not-a-remote-image"]').count(), 0);
    await shot(staff, "04-ticket-conversation");
    const context = staff.getByRole("complementary", { name: "Ticket details" });
    await context.getByText("Claimed contact", { exact: true }).waitFor();
    await context.getByText("Unverified", { exact: true }).waitFor();
    await action(staff, "Find contact matches").click();
    await context.getByText("Multiple candidates. Review each record.").waitFor();
    await action(staff, "Find order").click();
    await context.getByRole("button", { name: /SIM-1001/ }).click();
    await context.getByText("Delayed", { exact: true }).waitFor();
    await context.getByText("USD 90,071,992,547,409.93", { exact: true }).waitFor();
    // Put the lower context panel in the viewport while keeping the open ticket layout.
    await context.getByRole("region", { name: "Order details" }).scrollIntoViewIfNeeded();
    await shot(staff, "05-ticket-order-evidence");
    const allowed = await staff.getByLabel("Assignee", { exact: true }).locator("option").evaluateAll(options => options.map(option => option.value));
    assert.ok(!allowed.includes(uuid(304)) && !allowed.includes(uuid(305)) && !allowed.includes(uuid(399)));
    await staff.getByLabel("Assignee", { exact: true }).selectOption(uuid(302));
    await action(staff, "Save assignment").click();
    await staff.getByText("Revision 2", { exact: true }).waitFor();
    await action(staff, "Internal notes").click();
    await staff.getByLabel("Add an internal note").fill(noteText);
    await action(staff, "Add internal note").click();
    await staff.getByText(noteText, { exact: true }).waitFor();
    await action(staff, "Conversation").click();
    assert.equal(await staff.getByText(noteText, { exact: true }).count(), 0);
    const replyUrl = api(`/orgs/shop-a/tickets/${ticketId}/messages`);
    let replyWrites = 0;
    await staff.route(replyUrl, async route => {
      if (route.request().method() !== "POST") { await route.continue(); return; }
      replyWrites++;
      const response = await route.fetch(); assert.equal(response.status(), 201); await route.abort("failed");
    }, { times: 1 });
    await staff.getByLabel("Record a local reply").fill(replyText);
    await action(staff, "Record reply").click();
    await staff.getByRole("alert").filter({ hasText: "The result is unknown" }).waitFor();
    assert.equal(await action(staff, "Record reply").isDisabled(), true);
    await staff.route(`${replyUrl}?limit=20`, route => route.fulfill({ status: 503,
      json: { error: { code: "dependency_unavailable" } } }), { times: 1 });
    await action(staff, "Refresh saved records").click();
    await staff.getByRole("alert").filter({ hasText: "FlowDesk is temporarily unavailable" }).waitFor();
    assert.equal(await action(staff, "I reviewed the saved records").isDisabled(), true);
    assert.equal(await action(staff, "Record reply").isDisabled(), true);
    await action(staff, "Refresh saved records").click();
    await staff.getByText(replyText, { exact: true }).waitFor();
    await action(staff, "I reviewed the saved records").click();
    assert.equal(replyWrites, 1);
    await staff.getByLabel("Status", { exact: true }).last().selectOption("pending");
    await action(staff, "Save status").click();
    await staff.getByText("Revision 3", { exact: true }).waitFor();
    await action(staff, "History").click();
    for (const event of ["Ticket created", "Assignment changed", "Status changed"]) await staff.getByText(event, { exact: true }).waitFor();
    await staff.reload();
    await staff.getByText("Revision 3", { exact: true }).waitFor();
    await staff.getByText(replyText, { exact: true }).waitFor();
    await action(staff, "Internal notes").click();
    await staff.getByText(noteText, { exact: true }).waitFor();
  });

  await stage("real customer, order and team screens", async () => {
    await staff.getByRole("link", { name: "Customers", exact: true }).click();
    await staff.getByLabel("Contact email").fill("ambiguous@shop-a.example");
    await action(staff, "Look up").click();
    await staff.getByRole("status").filter({ hasText: "More than one contact" }).waitFor();
    assert.equal(await staff.getByRole("link", { name: /Demo customer A0[12]/ }).count(), 2);
    await shot(staff, "06-customer-directory");
    await staff.getByRole("link", { name: /Demo customer A01/ }).click();
    await heading(staff, "Demo customer A01").waitFor();
    await staff.getByRole("link", { name: "Orders", exact: true }).click();
    await staff.getByLabel("Order number").fill("SIM-1001");
    await action(staff, "Look up").click();
    await staff.getByRole("link", { name: /SIM-1001/ }).click();
    await heading(staff, "Fulfillment").waitFor();
    await staff.getByText("Delayed", { exact: true }).waitFor();
    await staff.getByText("USD 90,071,992,547,409.93", { exact: true }).waitFor();
    await shot(staff, "07-order-fulfillment");
    await staff.getByRole("link", { name: "Team", exact: true }).click();
    await heading(staff, "Memberships").waitFor();
    await staff.getByText("Administrator", { exact: true }).first().waitFor();
    assert.equal(await staff.getByRole("button", { name: /invite|remove staff/i }).count(), 0);
    await shot(staff, "13-team-roster");
  });

  const other = await pageAt();
  await stage("ticket creation, dialog Escape, ETag conflict and explicit resubmission", async () => {
    await staff.getByRole("link", { name: "Inbox", exact: true }).click();
    await action(staff, "New ticket").click();
    await staff.getByRole("dialog", { name: "New ticket" }).waitFor();
    await staff.keyboard.press("Escape");
    await staff.waitForFunction(() => document.activeElement?.textContent?.trim() === "New ticket");
    assert.equal(await action(staff, "New ticket").evaluate(node => node === document.activeElement), true);
    await action(staff, "New ticket").click();
    await staff.getByRole("dialog").getByLabel("Subject").fill(createdSubject);
    await action(staff, "Create ticket").click();
    await heading(staff, createdSubject).waitFor();
    await heading(staff, "No conversation yet").waitFor();
    createdId = new URL(staff.url()).pathname.split("/").at(-1);
    await goto(other, `/staff/shop-a/inbox/${createdId}`);
    await signIn(other, "admin-a");
    await heading(other, createdSubject).waitFor();
    await other.getByText("Revision 1", { exact: true }).waitFor();
    await staff.getByLabel("Priority", { exact: true }).last().selectOption("high");
    await action(staff, "Save priority").click();
    await staff.getByText("Revision 2", { exact: true }).waitFor();
    other.on("request", req => { if (req.method() === "PATCH" && req.url().endsWith(createdId)) priorRequestCount++; });
    await other.getByLabel("Status", { exact: true }).last().selectOption("pending");
    await action(other, "Save status").click();
    await other.getByRole("alert").filter({ hasText: "This ticket changed" }).waitFor();
    await other.getByText("Revision 2", { exact: true }).waitFor();
    assert.equal(priorRequestCount, 1);
    assert.equal(await action(other, "Save status").isDisabled(), true);
    assert.equal(await other.getByLabel("Status", { exact: true }).last().inputValue(), "pending");
    await shot(other, "12-stale-revision");
    await action(other, "Review current values").click();
    await action(other, "Save status").click();
    await other.getByText("Revision 3", { exact: true }).waitFor();
    assert.equal(priorRequestCount, 2);
  });

  await stage("tenant switch with overlapping IDs, a delayed real A read and a committed A write", async () => {
    await staff.reload();
    await heading(staff, createdSubject).waitFor();
    await staff.getByText("Revision 3", { exact: true }).waitFor();
    const written = paused();
    const releaseWrite = paused();
    const writeDelivered = paused();
    await staff.route(api(`/orgs/shop-a/tickets/${createdId}`), async route => {
      if (route.request().method() !== "PATCH") { await route.continue(); return; }
      const response = await route.fetch();
      assert.equal(response.status(), 200);
      assert.equal((await response.json()).revision, 4);
      written.release();
      await releaseWrite.ready;
      await route.fulfill({ response }).catch(() => undefined);
      writeDelivered.release();
    });
    await staff.getByLabel("Priority", { exact: true }).last().selectOption("urgent");
    await action(staff, "Save priority").click();
    await milestone(written, "an A ticket update committed independently of navigation");
    const id = uuid(3018);
    const fetched = paused();
    const release = paused();
    const delivered = paused();
    await staff.route(api(`/orgs/shop-a/tickets/${id}`), async route => {
      const response = await route.fetch();
      const body = await response.json();
      assert.ok(body.subject.endsWith("[A]"));
      fetched.release();
      await release.ready;
      await route.fulfill({ response }).catch(() => undefined);
      delivered.release();
    }, { times: 1 });
    await navigate(staff, `/staff/shop-a/inbox/${id}`);
    await milestone(fetched, "a real Shop A detail response");
    await organization(staff).selectOption("shop-b");
    await heading(staff, "Synthetic shop B").waitFor();
    await navigate(staff, `/staff/shop-b/inbox/${id}`);
    await heading(staff, "Address-free shipping question [B]").waitFor();
    await staff.evaluate(oldSubject => {
      window.flowdeskStaleRender = false;
      window.flowdeskTenantObserver = new MutationObserver(() => {
        if ([oldSubject, "Address-free shipping question [A]", "Ticket updated."].some(text =>
          document.getElementById("staff-content")?.textContent?.includes(text))) window.flowdeskStaleRender = true;
      });
      window.flowdeskTenantObserver.observe(document.getElementById("staff-content"), { subtree: true, childList: true, characterData: true });
    }, createdSubject);
    release.release(); await milestone(delivered, "release of the Shop A detail response");
    releaseWrite.release(); await milestone(writeDelivered, "release of the committed Shop A write response");
    assert.equal(await staff.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => {
      window.flowdeskTenantObserver.disconnect(); resolve(window.flowdeskStaleRender);
    })))), false);
    assert.equal(await heading(staff, "Address-free shipping question [A]").count(), 0);
    assert.equal(await action(staff, "Save assignment").count(), 0);
    assert.equal(await staff.getByRole("link", { name: "Team", exact: true }).count(), 0);
    const unauthorized = await staff.request.get(api("/orgs/shop-b/memberships"));
    assert.equal(unauthorized.status(), 403);
    await navigate(staff, "/staff/shop-b/team");
    await heading(staff, "Access unavailable").waitFor();
    await staff.route(/\/api\/v1\/orgs\/shop-b\/orders\?/, route => route.fulfill({ status: 403,
      json: { error: { code: "forbidden" } } }), { times: 1 });
    await navigate(staff, "/staff/shop-b/orders");
    await staff.getByRole("alert").filter({ hasText: "You do not have permission" }).waitFor();
  });

  await stage("responsive widths, mobile journey, visible focus, private storage", async () => {
    const id = uuid(3018);
    for (const width of [360, 390, 768, 1024, 1440, 1920]) {
      await staff.setViewportSize({ width, height: width < 600 ? 844 : 1000 });
      await navigate(staff, `/staff/shop-b/inbox/${id}`);
      await heading(staff, "Address-free shipping question [B]").waitFor();
      assert.equal(await staff.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, `Ticket overflow at ${width}px`);
      assert.equal(await staff.getByRole("main").count(), 1);
      if (width === 1024) {
        const details = staff.locator(".fd-context-disclosure");
        await details.locator("summary").focus();
        await staff.keyboard.press("Enter");
        assert.equal(await details.getAttribute("open"), null);
        await staff.keyboard.press("Enter");
        assert.notEqual(await details.getAttribute("open"), null);
      }
      if (width === 390) {
        await staff.evaluate(() => window.scrollTo(0, 0));
        await shot(staff, "11-mobile-ticket");
        await staff.getByRole("link", { name: "Back to tickets", exact: true }).filter({ visible: true }).click();
        await staff.getByRole("link", { name: /Address-free shipping question \[B\]/ }).waitFor();
        await staff.evaluate(() => window.scrollTo(0, 0));
        await shot(staff, "10-mobile-inbox");
        assert.equal(await staff.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
      }
    }
    assert.deepEqual(await staff.evaluate(() => [localStorage.length, sessionStorage.length,
      document.cookie.includes("flowdesk_dev="), Boolean(window.flowdeskInert)]), [0, 0, false, false]);
    const skip = staff.getByRole("link", { name: "Skip to workspace" });
    await skip.focus();
    assert.equal(await skip.evaluate(node => window.getComputedStyle(node).outlineStyle), "solid");
    assert.equal(await staff.evaluate(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches), true);
  });

  await stage("logout, real expired session and actual foreign-ticket denial", async () => {
    await action(staff, "Sign out").click(); await heading(staff, "Staff sign-in").waitFor();
    assert.equal(await heading(staff, "Synthetic shop B").count(), 0);
    await goto(staff, `/staff/shop-a/inbox/${ticketId}`); await signIn(staff, "agent-b");
    await staff.getByRole("alert").filter({ hasText: "Organization unavailable" }).waitFor();
    const foreign = await staff.request.get(api(`/orgs/shop-b/tickets/${ticketId}`));
    assert.equal(foreign.status(), 404);
    await navigate(staff, `/staff/shop-b/inbox/${ticketId}`);
    await staff.getByRole("alert").filter({ hasText: "Ticket unavailable" }).waitFor();
    const actor = await staff.request.get(api("/auth/session"));
    const proof = (await actor.json()).csrf_token;
    assert.equal((await staff.request.post(api("/auth/logout"), {
      headers: { "X-CSRF-Token": proof, Origin: base },
    })).status(), 204);
    await action(staff, "Try again").click();
    await heading(staff, "Staff sign-in").waitFor();
    await staff.getByRole("alert").filter({ hasText: "Your session expired" }).waitFor();
  });

  console.log(JSON.stringify({ browser: browser.version(), checks, screenshots: artifacts, ticketId, subject, noteText, replyText, createdId }));
} finally {
  await browser.close();
}
