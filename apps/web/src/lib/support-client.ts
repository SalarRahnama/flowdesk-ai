import type { components } from "./api.generated";

export type Schema<K extends keyof components["schemas"]> = components["schemas"][K];
export type Workspace = Schema<"Workspace">;
export type Ticket = Schema<"TicketView">;
export type Page<T> = { items: T[]; next_cursor: string | null };

export class RequestError extends Error {
  constructor(readonly status: number, readonly code: string, readonly retryAt?: number,
              readonly requestId?: string) {
    super(code);
  }
}

export function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function pageResponse(value: unknown) {
  return record(value) && Array.isArray(value.items) && value.items.every(record) &&
    (value.next_cursor === null || typeof value.next_cursor === "string");
}

export function ticketResponse(value: unknown) {
  return record(value) && typeof value.id === "string" && typeof value.subject === "string" &&
    typeof value.revision === "number" && ["open", "pending", "closed"].includes(String(value.status)) &&
    ["low", "normal", "high", "urgent"].includes(String(value.priority));
}

export function sessionResponse(value: unknown) {
  return record(value) && typeof value.user_id === "string" && typeof value.email === "string" &&
    typeof value.csrf_token === "string";
}

export function workspaceResponse(value: unknown) {
  return record(value) && typeof value.org_id === "string" && typeof value.slug === "string" &&
    typeof value.member_id === "string" && typeof value.name === "string" &&
    ["administrator", "support"].includes(String(value.role)) && Array.isArray(value.capabilities) &&
    Array.isArray(value.support_capabilities) && value.support_capabilities.every(x => typeof x === "string");
}

export function query(input: Record<string, string | number | undefined | null>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(input)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  return search.size ? `?${search}` : "";
}

export const orgPath = (org: string) => `/orgs/${encodeURIComponent(org)}`;

export async function request<T>(path: string, options: {
  method?: "POST" | "PATCH" | "DELETE"; body?: object; csrf?: string; etag?: string; key?: string;
  upload?: { file: File; mime: string; metadata: string; key: string };
  signal?: AbortSignal; validate?: (value: unknown) => boolean;
} = {}): Promise<{ data: T; etag: string | null; location: string | null }> {
  if (!/^\/(?:auth|organizations|orgs|intake)(?:\/|\?|$)/.test(path) || /[\\#]/.test(path)) {
    throw new RequestError(0, "invalid_route");
  }
  const headers = new Headers({ Accept: "application/json" });
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.csrf) headers.set("X-CSRF-Token", options.csrf);
  if (options.etag) headers.set("If-Match", options.etag);
  if (options.key) headers.set("Idempotency-Key", options.key);
  if (options.upload) {
    headers.set("Content-Type", options.upload.mime);
    headers.set("X-Knowledge-Metadata", options.upload.metadata);
    headers.set("Idempotency-Key", options.upload.key);
  }
  const deadline = AbortSignal.timeout(options.upload ? 26_000 : path.endsWith("/knowledge/retrievals") ? 13_000 : 11_000);
  const signal = options.signal ? AbortSignal.any([options.signal, deadline]) : deadline;
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: options.method ?? "GET", body: options.upload?.file ?? (options.body ? JSON.stringify(options.body) : undefined),
      headers, signal, cache: "no-store", credentials: options.key ? "omit" : "same-origin", redirect: "error",
    });
  } catch (reason) {
    if (options.signal?.aborted) throw reason;
    throw new RequestError(0, "connection_lost");
  }
  if (options.signal?.aborted) throw options.signal.reason;
  let body: unknown;
  if (response.status !== 204) {
    try { body = await response.json(); } catch { body = undefined; }
  }
  if (options.signal?.aborted) throw options.signal.reason;
  if (!response.ok) {
    const retry = response.headers.get("Retry-After");
    const id = response.headers.get("X-Request-ID");
    throw new RequestError(response.status,
      record(body) && record(body.error) && typeof body.error.code === "string" ? body.error.code : "http_error",
      retry && /^\d{1,5}$/.test(retry) ? Date.now() + Number(retry) * 1000 : undefined,
      id && /^[0-9a-f-]{36}$/i.test(id) ? id : undefined);
  }
  if (response.status !== 204 && (!record(body) || (options.validate && !options.validate(body)))) {
    throw new RequestError(0, "invalid_response");
  }
  return { data: body as T, etag: response.headers.get("ETag"), location: response.headers.get("Location") };
}

export function isUncertain(reason: unknown) {
  return !(reason instanceof RequestError) || reason.status === 0 || reason.status === 408 || reason.status >= 500;
}

export function errorText(reason: unknown, fallback = "The request could not be completed.") {
  if (!(reason instanceof RequestError)) return fallback;
  switch (reason.status) {
    case 0: return "The connection could not be confirmed. Check your connection and try again.";
    case 400: return "The request could not be read. Refresh and try again.";
    case 401: return "Your session expired. Sign in again.";
    case 403: return "You do not have permission for this action.";
    case 404: return "This resource is unavailable.";
    case 409: return "This request conflicts with an existing operation.";
    case 412: return "This ticket changed. Review the latest values before trying again.";
    case 413: return "The request is too large. Shorten the message and try again.";
    case 422: return "Check the values and try again.";
    case 428: return "Refresh the ticket to obtain its current revision.";
    case 429: return "Too many requests. Wait before trying again.";
    case 502:
    case 503: return "FlowDesk is temporarily unavailable. Try again shortly.";
    default: return fallback;
  }
}
