"use client";

import { useEffect, useState } from "react";
import { parseLive, parseReady, type HealthPath, type Ready } from "../lib/health";

type Observation = { live: boolean; ready: Ready | null; checkedAt: Date };
type State = "available" | "unavailable" | "unknown";
type StatusRow = { label: string; tone: State; value: string };

async function observe(probe: HealthPath, signal: AbortSignal) {
  try {
    const response = await fetch(`/api/health/${probe}`, { cache: "no-store", signal });
    return { status: response.status, body: (await response.json()) as unknown };
  } catch {
    return null;
  }
}

function statusLabel(state: State) {
  if (state === "available") return "Available";
  if (state === "unavailable") return "Unavailable";
  return "Unknown";
}

export function ServiceStatus() {
  const [observation, setObservation] = useState<Observation | null>(null);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    async function check() {
      const [live, ready] = await Promise.all([
        observe("live", controller.signal),
        observe("ready", controller.signal),
      ]);
      if (controller.signal.aborted) return;
      setObservation({
        live: live?.status === 200 && parseLive(live.body) !== null,
        ready: ready && (ready.status === 200 || ready.status === 503) ? parseReady(ready.body) : null,
        checkedAt: new Date(),
      });
    }
    void check();
    const timer = window.setInterval(() => void check(), 5_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [refresh]);

  const status = !observation
    ? "Checking services"
    : !observation.live || !observation.ready
      ? "API could not be reached"
      : observation.ready.status === "ready"
        ? "All dependencies available"
        : "Service degraded";

  const rows: StatusRow[] = observation
    ? [
        {
          label: "API liveness",
          tone: observation.live ? ("available" as const) : ("unknown" as const),
          value: observation.live ? "Live" : "Unreachable",
        },
        {
          label: "API readiness",
          tone:
            observation.ready?.status === "ready"
              ? ("available" as const)
              : observation.ready?.status === "unavailable"
                ? ("unavailable" as const)
                : ("unknown" as const),
          value:
            observation.ready?.status === "ready"
              ? "Ready"
              : observation.ready?.status === "unavailable"
                ? "Not ready"
                : "Unknown",
        },
        ...(["database", "redis"] as const).map((dependency): StatusRow => {
          const tone = observation.ready?.[dependency] ?? "unknown";
          return { label: dependency === "database" ? "PostgreSQL" : "Redis", tone, value: statusLabel(tone) };
        }),
      ]
    : ["API liveness", "API readiness", "PostgreSQL", "Redis"].map((label) => ({
        label,
        tone: "unknown" as const,
        value: "Checking",
      }));

  return (
    <section className="panel" aria-label="Service health">
      <div className="panel-heading">
        <p role="status">{status}</p>
        <button type="button" onClick={() => setRefresh((value) => value + 1)}>
          Refresh
        </button>
      </div>
      <dl>
        {rows.map(({ label, tone, value }) => (
          <div className="row" key={label}>
            <dt>{label}</dt>
            <dd data-state={tone}>{value}</dd>
          </div>
        ))}
      </dl>
      {observation && (
        <footer>
          Last checked{" "}
          <time dateTime={observation.checkedAt.toISOString()}>
            {observation.checkedAt.toLocaleTimeString()}
          </time>
        </footer>
      )}
    </section>
  );
}
