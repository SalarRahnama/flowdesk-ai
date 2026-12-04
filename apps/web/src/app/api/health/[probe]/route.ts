import { parseLive, parseReady } from "../../../../lib/health";

const headers = { "Cache-Control": "no-store" };

export async function GET(
  _request: Request,
  context: { params: Promise<{ probe: string }> },
): Promise<Response> {
  const { probe } = await context.params;
  if (probe !== "live" && probe !== "ready") {
    return Response.json({ error: "not_found" }, { status: 404, headers });
  }

  const upstream = process.env.FLOWDESK_API_INTERNAL_URL;
  if (!upstream) {
    return Response.json({ error: "upstream_unavailable" }, { status: 502, headers });
  }

  try {
    const response = await fetch(new URL(`/health/${probe}`, upstream), {
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(2_800),
    });
    const data: unknown = await response.json();
    if (probe === "live" && response.status === 200) {
      const live = parseLive(data);
      if (live) return Response.json(live, { headers });
    }
    if (probe === "ready") {
      const ready = parseReady(data);
      if (ready && response.status === (ready.status === "ready" ? 200 : 503)) {
        return Response.json(ready, { status: response.status, headers });
      }
    }
  } catch {
    // The browser receives a minimal transport error without internal connection details.
  }
  return Response.json({ error: "upstream_unavailable" }, { status: 502, headers });
}
