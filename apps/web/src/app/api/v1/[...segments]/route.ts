const prefix = "/api/v1/";
const maxBody = 4096;
const slug = "[a-z0-9]+(?:-[a-z0-9]+)*";
const uuid = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";
const orgRoute = new RegExp("^orgs/" + slug + "(/memberships(/" + uuid + ")?)?$");
const intakeRoute = new RegExp("^intake/" + slug + "$");
const documents = "knowledge/documents";
const version = documents + "/" + uuid + "/versions";
const uploadRoute = new RegExp("^orgs/" + slug + "/(" + documents + "|" + version + ")$");
const queryPage = ["limit", "cursor"];
let activeUploads = 0;

function uploadLimit(name: string, maximum: number) {
  const parsed = Number(process.env[name] ?? maximum);
  if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > maximum) {
    throw new Error("Invalid knowledge upload limit");
  }
  return parsed;
}

const business = [
  { path: "tickets", methods: ["GET", "POST"], query: ["limit", "cursor", "status", "priority", "assignee_id", "unassigned"] },
  { path: "tickets/" + uuid, methods: ["GET", "PATCH"], query: [] },
  { path: "tickets/" + uuid + "/assignments", methods: ["POST"], query: [] },
  { path: "tickets/" + uuid + "/(messages|notes)", methods: ["GET", "POST"], query: ["limit", "cursor"] },
  { path: "tickets/" + uuid + "/events", methods: ["GET"], query: ["limit", "cursor"] },
  { path: "customers", methods: ["GET"], query: ["limit", "cursor", "email"] },
  { path: "orders", methods: ["GET"], query: ["limit", "cursor", "order_number", "customer_id"] },
  { path: "(customers|orders)/" + uuid, methods: ["GET"], query: [] },
  { path: documents, methods: ["GET", "POST"], query: queryPage },
  { path: documents + "/" + uuid, methods: ["GET", "DELETE"], query: [] },
  { path: version, methods: ["GET", "POST"], query: queryPage },
  { path: version + "/" + uuid, methods: ["GET"], query: [] },
  { path: version + "/" + uuid + "/chunks", methods: ["GET"], query: queryPage },
  { path: version + "/" + uuid + "/publish", methods: ["POST"], query: [] },
  { path: "jobs/" + uuid, methods: ["GET"], query: [] },
  { path: "knowledge/retrievals", methods: ["POST"], query: [] },
  { path: "knowledge/citations/resolve", methods: ["POST"], query: [] },
  { path: "knowledge/profile", methods: ["GET", "POST"], query: [] },
  { path: "knowledge/versions/" + uuid + "/reindex", methods: ["POST"], query: [] },
].map(({ path, methods, query }) => ({
  pattern: new RegExp("^orgs/" + slug + "/" + path + "$"), methods, query,
}));

function routePolicy(method: string, route: string): string[] | null {
  if (method === "POST" && intakeRoute.test(route) && route.split("/")[1].length <= 63) return [];
  if (method === "GET" && ["auth/csrf", "auth/session", "organizations"].includes(route)) {
    return [];
  }
  if (method === "POST" && ["auth/login", "auth/logout", "auth/activity"].includes(route)) return [];
  if (!route.startsWith("orgs/") || route.split("/")[1].length > 63) return null;
  const support = business.find(rule => rule.pattern.test(route));
  if (support) return support.methods.includes(method) ? (method === "GET" ? support.query : []) : null;
  if (!orgRoute.test(route)) return null;
  const count = route.split("/").length;
  if (method === "GET") return count === 3 ? ["after", "limit"] : [];
  if ((method === "POST" && count === 3) || (method === "PATCH" && count === 4)) return [];
  return null;
}

function error(code: string, status: number, retryAfter?: string) {
  const requestId = crypto.randomUUID();
  const headers = new Headers({ "Cache-Control": "no-store", "X-Request-ID": requestId });
  if (retryAfter) headers.set("Retry-After", retryAfter);
  return Response.json({ error: { code, message: "Request could not be completed.", request_id: requestId } },
    { status, headers });
}

class BodyTimeout extends Error {}

async function bodyFor(request: Request, limit: number, timeout: number) {
  if (!request.body) return null;
  const reader = request.body.getReader();
  const body = new Uint8Array(limit);
  let length = 0;
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    void reader.cancel().catch(() => undefined);
  }, timeout);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (timedOut) throw new BodyTimeout();
      if (done) return body.slice(0, length);
      if (length + value.byteLength > limit) {
        void reader.cancel().catch(() => undefined);
        throw new RangeError("Body too large");
      }
      body.set(value, length);
      length += value.byteLength;
    }
  } finally {
    clearTimeout(timer);
    reader.releaseLock();
  }
}

async function proxy(request: Request, context: { params: Promise<{ segments: string[] }> }) {
  const { segments } = await context.params;
  const route = segments.join("/");
  const incoming = new URL(request.url);
  const query = routePolicy(request.method, route);
  if (query === null || incoming.pathname !== prefix + route) {
    return error("not_found", 404);
  }

  const search = incoming.searchParams;
  if ([...search.keys()].some(key => !query.includes(key) || search.getAll(key).length !== 1)) {
    return error("invalid_query", 400);
  }
  const base = process.env.FLOWDESK_API_INTERNAL_URL;
  if (!base) return error("upstream_unavailable", 502);

  const upload = request.method === "POST" && uploadRoute.test(route);
  let slot = false;
  try {
    const limit = upload ? uploadLimit("FLOWDESK_KNOWLEDGE_FILE_BYTES", 10 * 1024 * 1024) : maxBody;
    if (upload) {
      if (activeUploads >= uploadLimit("FLOWDESK_KNOWLEDGE_ACTIVE", 4)) return error("knowledge_quota", 429, "5");
      activeUploads += 1;
      slot = true;
    }
    const headers = new Headers();
    const publicIntake = intakeRoute.test(route);
    const forwarded = publicIntake ? ["content-type", "origin", "idempotency-key"] :
      ["content-type", "cookie", "origin", "x-csrf-token", "if-match"];
    if (upload) forwarded.push("idempotency-key", "x-knowledge-metadata", "content-encoding");
    for (const name of forwarded) {
      const value = request.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    const body = request.method === "GET" ? null : await bodyFor(request, limit, upload ? 8_000 : 4_000);
    const upstream = new URL(prefix + route, base);
    upstream.search = search.toString();
    const inference = route.endsWith("/knowledge/retrievals");
    const response = await fetch(upstream, {
      method: request.method,
      body,
      headers,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(upload ? 15_000 : inference ? 11_000 : 5_000),
    });
    const output = new Headers({ "Cache-Control": "no-store" });
    for (const name of ["content-type", "retry-after", "x-request-id", "location", "etag"]) {
      const value = response.headers.get(name);
      if (value !== null) output.set(name, value);
    }
    if (!publicIntake) {
      for (const cookie of response.headers.getSetCookie()) output.append("Set-Cookie", cookie);
    }
    return new Response(response.status === 204 ? null : await response.arrayBuffer(), {
      status: response.status,
      headers: output,
    });
  } catch (reason) {
    if (reason instanceof BodyTimeout) return error("body_timeout", 408);
    return reason instanceof RangeError ? error("body_too_large", 413) : error("upstream_unavailable", 502);
  } finally {
    if (slot) activeUploads -= 1;
  }
}

export { proxy as GET, proxy as POST, proxy as PATCH, proxy as DELETE };
