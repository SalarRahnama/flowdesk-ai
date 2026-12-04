import type { components } from "./api.generated";

export type Live = components["schemas"]["LiveResponse"];
export type Ready = components["schemas"]["ReadyResponse"];
export type HealthPath = "live" | "ready";

export function parseLive(value: unknown): Live | null {
  return typeof value === "object" && value !== null && "status" in value && value.status === "live"
    ? { status: "live" }
    : null;
}

export function parseReady(value: unknown): Ready | null {
  if (
    typeof value !== "object" ||
    value === null ||
    !("database" in value) ||
    !("redis" in value) ||
    !("status" in value)
  ) {
    return null;
  }

  const { database, redis, status } = value;
  if (
    (database !== "available" && database !== "unavailable") ||
    (redis !== "available" && redis !== "unavailable")
  ) {
    return null;
  }

  const expectedStatus = database === "available" && redis === "available" ? "ready" : "unavailable";
  return status === expectedStatus ? { database, redis, status: expectedStatus } : null;
}
