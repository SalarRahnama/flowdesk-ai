"use client";

import { useEffect, useState } from "react";
import { failureText, profileName, validJob, when } from "../../lib/knowledge-client";
import { orgPath, request, RequestError, type Schema } from "../../lib/support-client";
import { Loading, Notice, ReadProblem, useScope } from "./support-ui";

export type Job = Schema<"KnowledgeJob">;

export function JobMonitor({ id, documentId, version, kind, completed, denied }: {
  id: string; documentId: string; version: string; kind: "source" | "index";
  completed: () => void; denied: () => void;
}) {
  const { org, expire } = useScope();
  const [job, setJob] = useState<Job>();
  const [problem, setProblem] = useState<unknown>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    let terminal = false;
    let failures = 0;
    let delayUntil = 0;
    let timer: ReturnType<typeof setTimeout>;
    let controller: AbortController | undefined;

    function schedule(delay: number) {
      clearTimeout(timer);
      if (active && !terminal && document.visibilityState !== "hidden") timer = setTimeout(poll, delay);
    }
    async function poll() {
      if (!active || terminal || controller || document.visibilityState === "hidden") return;
      if (delayUntil > Date.now()) { schedule(delayUntil - Date.now()); return; }
      const read = new AbortController();
      controller = read;
      let delay = 1_500;
      try {
        const { data } = await request<Job>(`${orgPath(org.slug)}/jobs/${id}`, { signal: read.signal, validate: validJob });
        if (!active || read.signal.aborted) return;
        if (data.id !== id || data.document_id !== documentId || data.version_id !== version) throw new RequestError(0, "invalid_response");
        setProblem(undefined);
        setJob(data);
        failures = 0;
        if (data.state === "complete" || data.state === "dead") {
          terminal = true;
          completed();
        } else if (data.phase === "retry" && data.next_eligible_at) {
          delay = Math.min(15_000, Math.max(delay, Date.parse(data.next_eligible_at) - Date.now()));
        }
      } catch (reason) {
        if (!active || read.signal.aborted) return;
        if (reason instanceof RequestError) {
          if (reason.status === 401) { terminal = true; expire(); return; }
          if (reason.status === 403) { terminal = true; denied(); return; }
          if (reason.status === 404) { terminal = true; setJob(undefined); }
          delayUntil = reason.retryAt ?? 0;
        }
        setProblem(reason);
        delay = Math.min(30_000, 2_000 * (2 ** Math.min(failures++, 4)));
      } finally {
        controller = undefined;
        if (read.signal.aborted) schedule(0);
        else schedule(Math.max(delay, delayUntil - Date.now()));
      }
    }
    function visibility() {
      if (document.visibilityState === "hidden") { clearTimeout(timer); controller?.abort(); }
      else schedule(0);
    }
    document.addEventListener("visibilitychange", visibility);
    schedule(0);
    return () => {
      active = false;
      clearTimeout(timer);
      controller?.abort();
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [attempt, completed, denied, documentId, expire, id, org.slug, version]);

  const phase = job?.state === "complete" ? "Complete" : job?.state === "dead" ? "Failed" :
    job?.phase === "retry" ? "Retry scheduled" : job?.phase === "processing" ? "Processing" : "Queued";
  const result = job?.completion;
  return <section className="fd-panel kn-panel" aria-label={`${kind === "index" ? "Indexing" : "Ingestion"} job`}>
    <div className="kn-section-head"><h2>{kind === "index" ? "Indexing job" : "Ingestion job"}</h2>
      <span className="kn-state" data-state={job?.state} role="status">{job ? phase : "Checking"}</span></div>
    {!job && !problem && <Loading text="Checking the durable job…" />}
    {problem !== undefined && (job ? <Notice tone="info">Job status could not be refreshed. The last confirmed phase is shown. Monitoring will retry.</Notice> :
      <ReadProblem error={problem} retry={problem instanceof RequestError && problem.status === 404 ? () => setAttempt(n => n + 1) : undefined} />)}
    {job && <>
      <dl className="kn-facts">
        <div><dt>Attempts</dt><dd>{job.attempts} / {job.max_attempts}</dd></div>
        <div><dt>Created</dt><dd>{when(job.created_at)}</dd></div>
        <div><dt>Updated</dt><dd>{when(job.updated_at)}</dd></div>
        {job.next_eligible_at && job.phase === "retry" && <div><dt>Next retry</dt><dd>{when(job.next_eligible_at)}</dd></div>}
        {job.target_profile && <div><dt>Target profile</dt><dd>{profileName(job.target_profile)}</dd></div>}
      </dl>
      {job.failure_code && <Notice tone={job.state === "dead" ? "error" : "info"}>{failureText(job.failure_code)}</Notice>}
      {job.state === "complete" && result && ("chunk_count" in result ?
        <Notice tone="success">Ingestion staged {result.chunk_count} extracted chunks. Publication is a separate action.</Notice> :
        <Notice tone="success">The server confirmed {result.unit_count} indexed evidence units.</Notice>)}
      <details className="kn-identifiers"><summary>Job references</summary><dl className="kn-facts">
        <div><dt>Job</dt><dd><code>{job.id}</code></dd></div><div><dt>Document</dt><dd><code>{job.document_id}</code></dd></div>
        <div><dt>Version</dt><dd><code>{job.version_id}</code></dd></div>
        {result && <div><dt>{"chunk_count" in result ? "Output digest" : "Source manifest"}</dt>
          <dd><code>{"chunk_count" in result ? result.output_digest : result.source_manifest}</code></dd></div>}
      </dl></details>
    </>}
  </section>;
}
