/* global AbortController, document, fetch, window, getComputedStyle, localStorage, sessionStorage */
import assert from "node:assert/strict";
import { Buffer } from "node:buffer";
import { createHash } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium, firefox, webkit } from "playwright-core";

const [origin, output, mode, engine = "chromium"] = process.argv.slice(2);
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
assert.ok(["offline", "semantic", "outage", "recovery", "compatibility", "active"].includes(mode));
const lines = [];
for await (const chunk of process.stdin) lines.push(chunk);
const config = JSON.parse(lines.join(""));
const browsers = { chromium, firefox, webkit };
const browser = await browsers[engine].launch({ executablePath: engine === "chromium" ? process.env.FLOWDESK_BROWSER_PATH || undefined : undefined });
const base = "/staff/shop-a/knowledge";
const api = "/api/v1/orgs/shop-a/knowledge";
const out = { mode, engine, browser: browser.version(), checks: [], screenshots: [], uploads: [], citations: [], transitions: [] };
const documentUrl = id => `${base}/documents/${id}`;
const versionUrl = item => `${documentUrl(item.document_id)}/versions/${item.version_id}`;
const button = (page, name) => page.getByRole("button", { name, exact: true });
const heading = (page, name) => page.getByRole("heading", { name, exact: true });
const sha256 = contents => createHash("sha256").update(contents).digest("hex");
const title = `Blue Finch ${mode} policy`;
const offlineText = 'Fictional Blue Finch parcel update. <em data-flowdesk-inert="true">Visible literal markup</em>';
const tracking = "My parcel has left. When will the carrier link start showing progress?";
const semanticText = "Tracking may remain quiet after dispatch until the carrier performs its first physical scan. A tracking link normally starts updating within one business day of carrier pickup. Support can review the shipment if the carrier has not scanned the parcel after one business day.";
const replacementText = "When a parcel leaves our fictional shop, the carrier link begins showing movement after the first network scan. Tracking may take two business days to update. Contact support if there is still no scan after two business days.";

async function check(id, fn) {
  const start = Date.now();
  try {
    await fn();
    out.checks.push({ id, exit_code: 0, elapsed_ms: Date.now() - start });
    process.stderr.write(`${mode}/${engine} ${id} passed\n`);
  }
  catch (error) { throw new Error(`${mode}/${engine} ${id}`, { cause: error }); }
}

async function shot(page, name) {
  if (!output || output === "-") return;
  const path = join(output, `${mode}-${name}.png`);
  await mkdir(output, { recursive: true });
  await page.screenshot({ path, animations: "disabled" });
  out.screenshots.push({ name, path, ...page.viewportSize() });
}

async function pageFor(actor, viewport = { width: 1440, height: 1000 }) {
  const context = await browser.newContext({ viewport, reducedMotion: "reduce" });
  const page = await context.newPage();
  page.setDefaultTimeout(13_000);
  await page.goto(origin + "/staff");
  await login(page, actor);
  return page;
}

async function login(page, actor) {
  await page.getByLabel("Email address").fill(`${actor}@flowdesk.test`);
  await page.getByLabel("Password", { exact: true }).fill(config.password);
  await button(page, "Sign in").click();
  await heading(page, "Choose a workspace").waitFor();
}

async function visit(page, route, title) {
  await page.goto(origin + route);
  if (title) await heading(page, title).waitFor();
}

async function call(page, path, method = "GET", body) {
  return page.evaluate(async ({ path, method, body }) => {
    const proof = method === "GET" ? null : await fetch("/api/v1/auth/session", { cache: "no-store" }).then(r => r.json());
    const response = await fetch(path, { method, cache: "no-store", headers: proof ? {
      "X-CSRF-Token": proof.csrf_token, ...(body ? { "Content-Type": "application/json" } : {}),
    } : undefined, body: body && JSON.stringify(body) });
    return { status: response.status, data: response.status === 204 ? null : await response.json() };
  }, { path, method, body });
}

async function fillUpload(page, name, contents, { replacement = false, future = false, pdf = false } = {}) {
  await button(page, replacement ? "Upload version" : "Upload document").click();
  const dialog = page.getByRole("dialog");
  if (!replacement) {
    await dialog.getByLabel("Document title").fill(name);
    await dialog.getByLabel("Policy scope").selectOption("shipping");
  }
  await dialog.getByLabel("Locale").fill(mode === "semantic" ? "en-NZ" : "en-IE");
  await dialog.getByLabel("Effective from", { exact: true }).fill(future ? "2099-01-01T00:00" : "2020-01-01T00:00");
  await dialog.locator('input[type="file"]').setInputFiles({ name: pdf ? "policy.pdf" : "policy.txt",
    mimeType: pdf ? "application/pdf" : "text/plain", buffer: Buffer.from(contents) });
  return dialog;
}

async function submitUpload(page, discard = false) {
  let first;
  let key;
  let sent;
  const filter = url => /^\/api\/v1\/orgs\/shop-a\/knowledge\/documents(?:\/[a-f0-9-]+\/versions)?$/.test(url.pathname);
  const intercept = async route => {
    if (route.request().method() !== "POST") { await route.continue(); return; }
    const headers = await route.request().allHeaders();
    const fingerprint = [headers["x-knowledge-metadata"], sha256(route.request().postDataBuffer())];
    assert.match(headers["idempotency-key"], /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
    const response = await route.fetch();
    assert.equal(response.status(), 202);
    const result = await response.json();
    if (first) {
      assert.equal(headers["idempotency-key"], key);
      assert.deepEqual(fingerprint, sent);
      assert.deepEqual(result, first);
    } else { first = result; key = headers["idempotency-key"]; sent = fingerprint; if (discard) { await route.abort(); return; } }
    await route.fulfill({ response });
  };
  await page.route(filter, intercept);
  try {
    await button(page, "Upload for processing").click();
    if (discard) {
      await page.getByRole("alert").filter({ hasText: "Upload acceptance could not be confirmed" }).waitFor();
      assert.equal(await page.locator('input[type="file"]').isDisabled(), true);
      await button(page, "Retry same upload").click();
    }
    await page.getByRole("link", { name: "Open processing status" }).waitFor();
    assert.ok(first?.job_id);
    out.uploads.push({ ...first, key, replayed: discard, source_sha256: sent[1] });
    await page.getByRole("link", { name: "Open processing status" }).click();
    return first;
  } finally { await page.unroute(filter, intercept); }
}

const monitor = (page, name = "Ingestion") => page.getByRole("region", { name: `${name} job` });
const phase = (page, name, state) => monitor(page, name).getByRole("status").filter({ hasText: new RegExp(`^${state}$`) });

async function publish(page, expected = 204) {
  await button(page, "Review publication").click();
  const response = page.waitForResponse(item => item.url().endsWith("/publish") && item.request().method() === "POST");
  await button(page, "Publish version").click();
  assert.equal((await response).status(), expected);
  await page.getByText(expected === 204 ? "Publication confirmed." : /Publication was rejected/).waitFor();
  await page.getByText("Refreshing current document state…").waitFor({ state: "hidden" });
}

async function index(page, item) {
  await button(page, "Queue semantic re-index").click();
  const done = page.waitForResponse(response => response.url().endsWith("/reindex"));
  await button(page, "Queue indexing").click();
  const response = await done;
  assert.equal(response.status(), 202);
  const { job_id } = await response.json();
  const again = await call(page, `${api}/versions/${item.version_id}/reindex`, "POST");
  assert.equal(again.status, 202);
  assert.equal(again.data.job_id, job_id);
  await phase(page, "Indexing", "Complete").waitFor({ timeout: 45_000 });
  await page.getByText("Compatible index verified", { exact: true }).waitFor();
  out.transitions.push({ version: item.version_id, index_job: job_id });
}

async function withdraw(page, item) {
  await visit(page, documentUrl(item.document_id));
  await button(page, "Withdraw document").click();
  await button(page, "Confirm withdrawal").click();
  await page.getByText(/Withdrawal confirmed/).waitFor();
  await page.getByText("Withdrawn", { exact: true }).first().waitFor();
}

async function retrieve(page, text, locale, expected = 200) {
  await page.getByLabel("Policy question").fill(text);
  await page.getByLabel("Locale", { exact: true }).fill(locale);
  const hit = page.waitForResponse(response => response.url().endsWith("/retrievals"));
  await button(page, "Search policies").click();
  const response = await hit;
  assert.equal(response.status(), expected);
  return response.json();
}

async function inspect(page, expected) {
  const response = page.waitForResponse(item => item.url().endsWith("/citations/resolve"));
  await button(page, "Inspect citation").first().click();
  const resolved = await response;
  assert.equal(resolved.status(), expected);
  const dialog = page.getByRole("dialog");
  if (expected === 200) await dialog.getByText("Last verified", { exact: true }).waitFor();
  else await dialog.getByRole("alert").filter({ hasText: /Citation is stale or unavailable/ }).waitFor();
  return resolved.json();
}

async function layout(page, mobile) {
  for (const width of [360, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: 1000 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, `${mobile} ${width}px`);
    if (width === 390) await shot(page, `mobile-${mobile}`);
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
}

async function adminAndAgent() {
  const admin = await pageFor("admin-a");
  const agent = await pageFor("agent-a");
  await check("D01", async () => {
    await visit(admin, "/staff/shop-a/inbox", "Inbox");
    await admin.getByRole("link", { name: "Knowledge", exact: true }).click();
    await heading(admin, "Knowledge library").waitFor();
    await visit(agent, "/staff/shop-a/inbox", "Inbox");
    await agent.getByRole("link", { name: "Knowledge", exact: true }).click();
    await heading(agent, "Policy retrieval").waitFor();
    assert.equal(await agent.getByRole("link", { name: "Documents", exact: true }).count(), 0);
    await visit(agent, base, "Knowledge access unavailable");
    assert.equal((await call(agent, `${api}/documents`)).status, 403);
    await visit(agent, `${base}/profile`, "Knowledge access unavailable");
    assert.equal((await call(agent, `${api}/profile`, "POST", { mode: "semantic" })).status, 403);
  });
  return [admin, agent];
}

async function offline() {
  const [admin, agent] = await adminAndAgent();
  let item;
  let first;
  await check("D04", async () => {
    let writes = 0;
    const watch = req => { if (req.method() === "POST" && req.url().endsWith("/knowledge/documents")) writes++; };
    admin.on("request", watch);
    const dialog = await fillUpload(admin, title, offlineText);
    const file = dialog.locator('input[type="file"]');
    for (const [name, type, buffer, message] of [
      ["bad.exe", "application/octet-stream", Buffer.from("data"), "Choose a .pdf, .txt or .md file."],
      ["too-large.txt", "text/plain", Buffer.alloc(10 * 1024 * 1024 + 1), "Choose a nonempty file of at most 10 MiB."],
    ]) {
      await file.setInputFiles({ name, mimeType: type, buffer });
      await button(admin, "Upload for processing").click();
      await dialog.getByText(message, { exact: true }).waitFor();
    }
    await file.setInputFiles({ name: "valid.txt", mimeType: "text/plain", buffer: Buffer.from(offlineText) });
    await dialog.getByLabel("Effective until").fill("2019-01-01T00:00");
    await button(admin, "Upload for processing").click();
    await dialog.getByText("The effective end must be later than the start.", { exact: true }).waitFor();
    assert.equal(writes, 0);
    admin.off("request", watch);
    await admin.keyboard.press("Escape");
  });
  await check("D21", async () => {
    await admin.bringToFront();
    const launch = button(admin, "Upload document");
    const contrast = await launch.evaluate(node => {
      function luminance(color) {
        const [red, green, blue] = color.match(/\d+/g).slice(0, 3).map(value => {
          const unit = Number(value) / 255;
          return unit <= 0.04045 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
      }
      const style = getComputedStyle(node);
      const values = [luminance(style.color), luminance(style.backgroundColor)].sort((a, b) => b - a);
      return (values[0] + 0.05) / (values[1] + 0.05);
    });
    assert.ok(contrast >= 4.5, `Upload button contrast ${contrast.toFixed(2)}`);
    out.contrast = { upload_button: Number(contrast.toFixed(2)) };
    for (let count = 0; count < 26 && !(await launch.evaluate(node => node === document.activeElement)); count++) {
      await admin.keyboard.press("Tab");
    }
    assert.equal(await launch.evaluate(node => node === document.activeElement), true, "Upload is reachable by Tab");
    await admin.keyboard.press("Enter");
    const dialog = admin.getByRole("dialog", { name: "Upload a policy document" });
    await dialog.waitFor();
    await shot(admin, "upload-dialog");
    const control = dialog.locator('input[type="file"]');
    const visited = [];
    for (let count = 0; count < 24 && !(await control.evaluate(node => node === document.activeElement)); count++) {
      await admin.keyboard.press("Tab");
      visited.push(await admin.evaluate(() => document.activeElement?.outerHTML.split(">")[0]));
    }
    assert.equal(await control.evaluate(node => node === document.activeElement), true, JSON.stringify(visited));
    assert.equal(await control.evaluate(node => getComputedStyle(node).outlineStyle), "solid");
    await admin.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    assert.equal(await launch.evaluate(node => node === document.activeElement), true);
    await layout(admin, "library");
    await visit(agent, `${base}/retrieval`, "Policy retrieval");
    await layout(agent, "retrieval");
  });
  await check("D03/D05/D06", async () => {
    await fillUpload(admin, title, offlineText);
    item = await submitUpload(admin, true);
    await phase(admin, "Ingestion", "Complete").waitFor();
    await monitor(admin).getByText(/Ingestion staged [0-9]+ extracted chunks/).waitFor();
    assert.equal((await call(admin, `${api}/documents/${item.document_id}`)).data.current_version, null);
    let terminalReads = 0;
    const count = req => { if (req.url().endsWith(`/jobs/${item.job_id}`)) terminalReads++; };
    admin.on("request", count);
    await sleep(1800);
    admin.off("request", count);
    assert.equal(terminalReads, 0);
    await shot(admin, "staged-version");
  });
  await check("D08", async () => {
    await button(admin, "Inspect extracted chunks").click();
    await heading(admin, "Extracted text").waitFor();
    await admin.getByText(offlineText, { exact: true }).waitFor();
    assert.equal(await admin.locator("[data-flowdesk-inert]").count(), 0);
    await admin.getByText(/Normalized offsets 0–/).waitFor();
    await admin.getByRole("region", { name: "Extracted text" }).scrollIntoViewIfNeeded();
    await shot(admin, "chunk-preview");
  });
  await check("D10", async () => { await publish(admin); await shot(admin, "published-version"); });
  await check("D07", async () => {
    await visit(admin, documentUrl(item.document_id), title);
    await fillUpload(admin, title, "%PDF-1.4\n", { replacement: true, pdf: true });
    const failed = await submitUpload(admin);
    await phase(admin, "Ingestion", "Failed").waitFor({ timeout: 45_000 });
    await admin.getByRole("alert").filter({ hasText: /PDF parser|support this PDF/ }).waitFor();
    const preserved = (await call(admin, `${api}/documents/${item.document_id}`)).data;
    assert.equal(preserved.current_version.id, item.version_id);
    assert.equal(preserved.latest_version.id, failed.version_id);
  });
  await check("D09/D10-rejected", async () => {
    await visit(admin, documentUrl(item.document_id), title);
    await fillUpload(admin, title, "Future fictional replacement policy", { replacement: true, future: true });
    const future = await submitUpload(admin);
    await phase(admin, "Ingestion", "Complete").waitFor();
    await publish(admin, 409);
    const snapshot = (await call(admin, `${api}/documents/${item.document_id}`)).data;
    assert.equal(snapshot.current_version.id, item.version_id);
    assert.equal(snapshot.latest_version.id, future.version_id);
    await admin.getByRole("region", { name: "Version history" }).scrollIntoViewIfNeeded();
    await shot(admin, "version-history");
  });
  await check("D02", async () => {
    await visit(admin, base, "Knowledge library");
    await heading(admin, "Policy documents").waitFor();
    const next = button(admin, "Next");
    await next.waitFor();
    const earlier = await admin.locator(".kn-row-title").evaluateAll(rows => rows.map(row => row.getAttribute("href")));
    assert.equal(earlier.length, 10);
    assert.equal(await admin.getByText("Orchard Shop B private policy", { exact: true }).count(), 0);
    await next.click();
    await admin.getByText("Page 2", { exact: true }).waitFor();
    await admin.locator(".kn-row-title").first().waitFor();
    const later = await admin.locator(".kn-row-title").evaluateAll(rows => rows.map(row => row.getAttribute("href")));
    assert.ok(later.length > 0 && later.length <= 10 && later.every(id => !earlier.includes(id)));
    assert.equal(await admin.getByText("Orchard Shop B private policy", { exact: true }).count(), 0);
    await button(admin, "Previous").click();
    await admin.getByText("Page 1", { exact: true }).waitFor();
    await admin.locator(".kn-row-title").first().waitFor();
    await shot(admin, "library");
    await layout(admin, "library");
  });
  await check("D12/D15/D17-offline", async () => {
    await visit(admin, `${base}/profile`, "Embedding profiles");
    await admin.getByText("Unavailable", { exact: true }).first().waitFor();
    assert.equal(await button(admin, "Review semantic activation").isDisabled(), true);
    await shot(admin, "embedding-profiles");
    await visit(agent, `${base}/retrieval`, "Policy retrieval");
    const response = await retrieve(agent, offlineText, "en-IE");
    assert.equal(response.profile, "offline-sha256-unit-v1");
    assert.ok(response.citations.some(row => row.version_id === item.version_id));
    first = await inspect(agent, 200);
    assert.equal(first.version_id, item.version_id);
    await agent.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
    const none = await retrieve(agent, offlineText, "fr-CA");
    assert.equal(none.status, "no_eligible_policy");
    await heading(agent, "No eligible current policy").waitFor();
  });
  await races(item);
  await check("D11/D17-offline", async () => {
    await retrieve(agent, offlineText, "en-IE");
    await withdraw(admin, item);
    await inspect(agent, 404);
    assert.equal(await agent.locator(".kn-excerpt").filter({ hasText: offlineText }).count(), 0);
    await agent.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
    const result = await retrieve(agent, offlineText, "en-IE");
    assert.ok(result.citations.every(row => row.document_id !== item.document_id));
  });
  out.citations.push({ version: first.version_id, evidence: first.evidence_id, resolved: 200, stale: 404 });
  out.document = item.document_id;
}

async function hold(page, matcher, operation, status) {
  let release;
  let received;
  let selected = false;
  const pending = new Promise(resolve => { release = () => { resolve(); void page.unroute(matcher, routeHandler); }; });
  const fetched = new Promise(resolve => { received = resolve; });
  const routeHandler = async route => {
    if (selected || route.request().method() !== operation) { await route.continue(); return; }
    selected = true;
    try {
      const response = await route.fetch();
      received({ status: response.status(), data: response.status() === 204 ? null : await response.json() });
      await pending;
      await route.fulfill({ response });
    } catch { received({ status: 0 }); }
  };
  await page.route(matcher, routeHandler);
  return { fetched: async () => {
    const timer = new AbortController();
    try {
      const result = await Promise.race([fetched, sleep(15_000, undefined, { signal: timer.signal }).then(() => ({ status: -1 }))]);
      assert.equal(result.status, status);
      return result.data;
    } finally { timer.abort(); }
  }, release };
}

async function races(item) {
  const admin = await pageFor("shared");
  const org = admin.getByLabel("Organization", { exact: true });
  const switchB = async (pending, modal = false) => {
    if (modal) await admin.evaluate(() => window.history.pushState(null, "", "/staff/shop-b/inbox"));
    else await org.selectOption("shop-b");
    await heading(admin, "Synthetic shop B").waitFor();
    pending.release();
    await heading(admin, "Inbox").waitFor();
    await admin.getByRole("link", { name: "Knowledge", exact: true }).click();
    await heading(admin, "Policy retrieval").waitFor();
    await sleep(250);
    for (const token of [title, offlineText, "Publication confirmed.", "Upload accepted."]) {
      assert.equal(await admin.getByText(token, { exact: true }).count(), 0);
    }
    assert.equal(await admin.getByText(/Cosine similarity [\d.-]+/).count(), 0);
    assert.equal(await admin.getByRole("dialog").count(), 0);
  };
  try {
    await check("D18", async () => {
      const scenarios = [
        ["document", `${api}/documents/${item.document_id}`, "GET", 200, async () => visit(admin, documentUrl(item.document_id))],
        ["job", `/api/v1/orgs/shop-a/jobs/${item.job_id}`, "GET", 200, async () => visit(admin, versionUrl(item))],
        ["profile", `${api}/profile`, "GET", 200, async () => visit(admin, `${base}/profile`)],
        ["chunk", `${api}/documents/${item.document_id}/versions/${item.version_id}/chunks`, "GET", 200, async () => {
          await visit(admin, versionUrl(item)); await button(admin, "Inspect extracted chunks").click();
        }],
        ["retrieval", `${api}/retrievals`, "POST", 200, async () => {
          await visit(admin, `${base}/retrieval`, "Policy retrieval");
          await admin.getByLabel("Policy question").fill(offlineText);
          await admin.getByLabel("Locale", { exact: true }).fill("en-IE");
          await button(admin, "Search policies").click();
        }],
      ];
      for (const [name, path, method, status, run] of scenarios) {
        const pending = await hold(admin, url => url.pathname === path, method, status);
        try { await run(); await pending.fetched(); await switchB(pending); }
        finally { pending.release(); }
        out.transitions.push({ delayed: name, released_after: "shop-b" });
      }
    });
    await check("E03-same-organization-navigation", async () => {
      const path = `${api}/documents/${item.document_id}`;
      const pending = await hold(admin, url => url.pathname === path, "GET", 200);
      try {
        await visit(admin, documentUrl(item.document_id));
        await pending.fetched();
        await admin.getByRole("link", { name: "Policy retrieval", exact: true }).click();
        await heading(admin, "Policy retrieval").waitFor();
        pending.release();
        await admin.getByLabel("Policy question").fill("Synthetic route revalidation");
        assert.equal(await admin.getByText(title, { exact: true }).count(), 0);
        assert.equal(await admin.locator(".kn-excerpt").count(), 0);
        assert.equal(await admin.getByRole("dialog").count(), 0);
      } finally { pending.release(); }
    });
    await check("D19", async () => {
      await visit(admin, base, "Knowledge library");
      await fillUpload(admin, "Late synthetic policy", "This accepted source was committed only in Shop A.");
      const accepting = await hold(admin, url => url.pathname === `${api}/documents`, "POST", 202);
      const submissionKey = admin.waitForRequest(req => req.method() === "POST" && new URL(req.url()).pathname === `${api}/documents`);
      let accepted;
      try {
        await button(admin, "Upload for processing").click();
        accepted = await accepting.fetched();
        out.late_upload = { ...accepted, key: (await (await submissionKey).allHeaders())["idempotency-key"] };
        await switchB(accepting, true);
      } finally { accepting.release(); }
      await visit(admin, versionUrl(accepted));
      await phase(admin, "Ingestion", "Complete").waitFor();
      const publishPath = `${api}/documents/${accepted.document_id}/versions/${accepted.version_id}/publish`;
      const publishing = await hold(admin, url => url.pathname === publishPath, "POST", 204);
      try {
        await button(admin, "Review publication").click();
        await button(admin, "Publish version").click();
        await publishing.fetched();
        await switchB(publishing, true);
      } finally { publishing.release(); }
      const second = await admin.context().newPage();
      await visit(second, "/staff/shop-a/inbox", "Inbox");
      await button(second, "Sign out").click();
      await heading(second, "Staff sign-in").waitFor();
      await login(second, "agent-b");
      await admin.bringToFront();
      await admin.getByText("agent-b@flowdesk.test", { exact: true }).waitFor();
      assert.equal((await admin.getByText("agent-b@flowdesk.test", { exact: true }).count()), 1);
      assert.equal(await admin.getByRole("link", { name: "Documents", exact: true }).count(), 0);
      assert.equal(await admin.getByText("Late synthetic policy", { exact: true }).count(), 0);
      const saved = await admin.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
      assert.equal(saved.includes(offlineText) || saved.includes("Late synthetic policy"), false);
      await second.close();
    });
  } finally { await admin.context().close(); }
}

async function semantic() {
  const [admin, agent] = await adminAndAgent();
  await check("D12", async () => {
    await visit(admin, `${base}/profile`, "Embedding profiles");
    await button(admin, "Review semantic activation").click();
    await button(admin, "Activate semantic profile").click();
    await admin.getByRole("alert").filter({ hasText: /required current publication/ }).waitFor();
    await withdraw(admin, config.blocker);
  });
  await visit(admin, base, "Knowledge library");
  await fillUpload(admin, title, semanticText);
  const original = await submitUpload(admin, true);
  await phase(admin, "Ingestion", "Complete").waitFor();
  await button(admin, "Inspect extracted chunks").click();
  await admin.getByText(semanticText, { exact: true }).waitFor();
  assert.equal((await call(admin, `${api}/documents/${original.document_id}`)).data.current_version, null);
  await check("D13", async () => index(admin, original));
  await monitor(admin, "Indexing").scrollIntoViewIfNeeded();
  await shot(admin, "indexing-complete");
  await publish(admin);
  assert.equal((await call(admin, `${api}/profile`)).data.active_profile, "offline-sha256-unit-v1");

  await visit(admin, `${base}/profile`, "Embedding profiles");
  await button(admin, "Review semantic activation").click();
  await button(admin, "Activate semantic profile").click();
  await admin.getByRole("article").filter({ hasText: "Local multilingual semantic retrieval" }).getByText("Active", { exact: true }).waitFor();
  await shot(admin, "embedding-profiles");

  let proof;
  await check("D14/D17-current", async () => {
    await visit(agent, `${base}/retrieval`, "Policy retrieval");
    const result = await retrieve(agent, tracking, "en-NZ");
    assert.equal(result.status, "evidence");
    assert.equal(result.profile, "e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3");
    assert.equal(result.citations[0].version_id, original.version_id);
    await agent.getByText(/Cosine similarity 0\./).first().waitFor();
    await shot(agent, "genuine-retrieval");
    await layout(agent, "retrieval");
    proof = await inspect(agent, 200);
    assert.equal(proof.checksum, sha256(proof.excerpt));
    await shot(agent, "citation-detail");
    await agent.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
  });
  await check("D15/D16", async () => {
    const insufficient = await retrieve(agent, config.abstain.query, config.abstain.locale);
    assert.equal(insufficient.status, "insufficient_relevance");
    assert.equal(insufficient.count, 0);
    await heading(agent, "Insufficient relevant evidence").waitFor();
    await shot(agent, "insufficient-evidence");
    const conflict = await retrieve(agent, config.conflict.query, config.conflict.locale);
    assert.equal(conflict.status, "conflict");
    assert.ok(new Set(conflict.citations.filter(citation => citation.conflict_key).map(citation => citation.document_id)).size >= 2);
    await agent.getByRole("status").filter({ hasText: /review the relevant sources/ }).waitFor();
    await shot(agent, "potential-conflict");
  });
  await retrieve(agent, tracking, "en-NZ");
  let replacement;
  await check("D09/D10/D13/D17", async () => {
    await visit(admin, documentUrl(original.document_id), title);
    await fillUpload(admin, title, replacementText, { replacement: true });
    replacement = await submitUpload(admin);
    await phase(admin, "Ingestion", "Complete").waitFor();
    assert.notEqual(replacement.version_id, original.version_id);
    assert.equal((await call(admin, `${api}/documents/${original.document_id}`)).data.current_version.id, original.version_id);
    await index(admin, replacement);
    await publish(admin);
    const response = await call(admin, `${api}/documents/${original.document_id}/versions/${original.version_id}`);
    assert.equal(response.data.publication_state, "superseded");
    await inspect(agent, 404);
    assert.equal(await agent.locator(".kn-excerpt").filter({ hasText: semanticText }).count(), 0);
    await shot(agent, "stale-citation");
    await agent.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
  });
  await check("D11/D17/foreign", async () => {
    await withdraw(admin, original);
    const none = await retrieve(agent, tracking, "en-NZ");
    assert.equal(none.status, "no_eligible_policy");
    const other = await pageFor("admin-b");
    try {
      await visit(other, `/staff/shop-b/knowledge/documents/${original.document_id}`);
      await other.getByRole("alert").waitFor();
      assert.equal((await call(other, `${api.replace("shop-a", "shop-b")}/documents/${original.document_id}`)).status, 404);
      assert.equal((await call(other, `${api}/documents/${original.document_id}`)).status, 404);
    } finally { await other.context().close(); }
  });
  out.document = original.document_id;
  out.citations.push({ version: proof.version_id, evidence: proof.evidence_id, resolved: 200, stale: 404 });
}

async function provider() {
  const page = await pageFor("agent-a");
  await check("D20", async () => {
    await visit(page, `${base}/retrieval`, "Policy retrieval");
    const state = await retrieve(page, config.conflict.query, "en", mode === "outage" ? 503 : 200);
    if (mode === "outage") {
      assert.equal(state.error.code, "embedding_unavailable");
      await page.getByRole("alert").filter({ hasText: "Semantic search is unavailable" }).waitFor();
      assert.equal(await page.getByText(/Cosine similarity/).count(), 0);
      await visit(page, "/staff/shop-a/inbox", "Inbox");
      assert.equal((await call(page, "/api/v1/orgs/shop-a/tickets?limit=1")).status, 200);
    } else {
      assert.equal(state.profile, "e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3");
      assert.ok(state.count > 0);
    }
  });
}

async function compatibility() {
  const [admin, agent] = await adminAndAgent();
  await check("D21", async () => {
    await visit(admin, base, "Knowledge library");
    for (const width of [360, 390, 768, 1024, 1440, 1920]) {
      await admin.setViewportSize({ width, height: 900 });
      assert.equal(await admin.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
    }
    await visit(agent, `${base}/retrieval`, "Policy retrieval");
    assert.equal((await retrieve(agent, "Fictional policy with no locale match", "en-ZA")).status, "no_eligible_policy");
  });
}

async function activeJob() {
  const admin = await pageFor("admin-a");
  await check("D06-active", async () => {
    await visit(admin, versionUrl(config.active));
    await phase(admin, "Ingestion", "Processing").waitFor();
    await monitor(admin).scrollIntoViewIfNeeded();
    await shot(admin, "ingestion-job");
  });
}

try {
  if (mode === "offline") await offline();
  else if (mode === "semantic") await semantic();
  else if (mode === "compatibility") await compatibility();
  else if (mode === "active") await activeJob();
  else await provider();
  process.stdout.write(JSON.stringify(out));
} finally { await browser.close(); }
