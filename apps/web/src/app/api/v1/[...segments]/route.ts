const prefix = "/api/v1/";
const maxBody = 4096;
const slug = "[a-z0-9]+(?:-[a-z0-9]+)*";
const uuid = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";
const orgRoute = new RegExp("^orgs/" + slug + "(/memberships(/" + uuid + ")?)?$");

function allows(method: string, route: string) {
  if (method === "GET" && ["auth/csrf", "auth/session", "organizations"].includes(route)) {
    return true;
  }
  if (method === "POST" && ["auth/login", "auth/logout", "auth/activity"].includes(route)) return true;
  if (!orgRoute.test(route) || route.split("/")[1].length > 63) return false;
  const count = route.split("/").length;
  return method === "GET" || (method === "POST" && count === 3) || (method === "PATCH" && count === 4);
}

function error(code: string, status: number) {
  return Response.json({ error: { code } }, { status, headers: { "Cache-Control": "no-store" } });
}

async function bodyFor(request: Request) {
  if (!request.body) return null;
  const reader = request.body.getReader();
  const body = new Uint8Array(maxBody);
  let length = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return body.slice(0, length);
      if (length + value.byteLength > maxBody) {
        void reader.cancel().catch(() => undefined);
        throw new RangeError("Body too large");
      }
      body.set(value, length);
      length += value.byteLength;
    }
  } finally {
    reader.releaseLock();
  }
}

async function proxy(request: Request, context: { params: Promise<{ segments: string[] }> }) {
  const { segments } = await context.params;
  const route = segments.join("/");
  const incoming = new URL(request.url);
  if (!allows(request.method, route) || incoming.pathname !== prefix + route) {
    return error("not_found", 404);
  }

  const search = incoming.searchParams;
  if (
    incoming.search &&
    (request.method !== "GET" || !route.endsWith("/memberships") ||
      [...search.keys()].some((key) => !["after", "limit"].includes(key) ||
        search.getAll(key).length !== 1))
  ) {
    return error("invalid_query", 400);
  }
  const base = process.env.FLOWDESK_API_INTERNAL_URL;
  if (!base) return error("upstream_unavailable", 502);

  try {
    const headers = new Headers();
    for (const name of ["content-type", "cookie", "origin", "x-csrf-token"]) {
      const value = request.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    const body = request.method === "GET" ? null : await bodyFor(request);
    const upstream = new URL(prefix + route, base);
    upstream.search = search.toString();
    const response = await fetch(upstream, {
      method: request.method,
      body,
      headers,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5_000),
    });
    const output = new Headers({ "Cache-Control": "no-store" });
    for (const name of ["content-type", "retry-after", "x-request-id", "location"]) {
      const value = response.headers.get(name);
      if (value !== null) output.set(name, value);
    }
    for (const cookie of response.headers.getSetCookie()) output.append("Set-Cookie", cookie);
    return new Response(response.status === 204 ? null : await response.arrayBuffer(), {
      status: response.status,
      headers: output,
    });
  } catch (reason) {
    return reason instanceof RangeError ? error("body_too_large", 413) : error("upstream_unavailable", 502);
  }
}

export { proxy as GET, proxy as POST, proxy as PATCH };
