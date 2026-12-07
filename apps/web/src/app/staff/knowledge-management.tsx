"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { effectiveLabel, knowledgeError, notifyEvidenceChange, OFFLINE, profileName, SEMANTIC, sourceLabel, uncertain, UUID, validProfile, when } from "../../lib/knowledge-client";
import { orgPath, record, request, RequestError, type Schema } from "../../lib/support-client";
import { label } from "../../lib/support-format";
import { Dialog, Empty, Icon, Loading, Notice, Pager, ReadProblem, useAction, usePage, useRead, useScope } from "./support-ui";
import { JobMonitor } from "./knowledge-jobs";
import { UploadDialog } from "./knowledge-upload";

type Document = Schema<"KnowledgeDocument">;
type Version = Schema<"KnowledgeVersion">;
type Profile = Schema<"ProfileState">;
type Chunk = Schema<"KnowledgeChunk">;
type Accepted = Schema<"AcceptedUpload">;
const documentRecord = (value: unknown) => record(value) && typeof value.id === "string" && typeof value.title === "string";
const versionRecord = (value: unknown) => record(value) && typeof value.id === "string" && typeof value.version_number === "number";
const indexAccepted = (value: unknown) => record(value) && typeof value.job_id === "string" && UUID.test(value.job_id);
const forbidden = (error: unknown) => error instanceof RequestError && (error.status === 401 || error.status === 403);
const publication = (state: string) => state === "current" ? "Published" : label(state);

export function useKnowledgeAuthority(error: unknown, denied: () => void) {
  useEffect(() => { if (error instanceof RequestError && error.status === 403) denied(); }, [denied, error]);
}

function PublicationChip({ state }: { state: string }) {
  return <span className="kn-state" data-state={state}>{publication(state)}</span>;
}


function VersionLink({ url, version, children }: { url: string; version: string; children: React.ReactNode }) {
  return <Link href={`${url}/versions/${version}`}>{children}</Link>;
}

export function KnowledgeLibrary({ api, url, denied }: { api: string; url: string; denied: () => void }) {
  const [upload, setUpload] = useState(false);
  const [accepted, setAccepted] = useState<Accepted>();
  const page = usePage<Document>(`${api}/documents`, { limit: 10 });
  useKnowledgeAuthority(page.error, denied);
  if (forbidden(page.error)) return <ReadProblem error={page.error} />;
  return <>
    <header className="kn-page-head"><div><h1>Knowledge library</h1><p>Manage the policies staff can find and cite.</p></div>
      <button type="button" className="fd-primary" onClick={() => { setAccepted(undefined); setUpload(true); }}><Icon name="plus" />Upload document</button></header>
    {accepted && <Notice tone="success">Upload accepted. The durable job will process the source before it can be published. <VersionLink
      url={`${url}/documents/${accepted.document_id}`} version={accepted.version_id}>Open processing status</VersionLink></Notice>}
    <section className="fd-panel kn-table-panel" aria-labelledby="knowledge-documents">
      <div className="kn-table-head"><div><h2 id="knowledge-documents">Policy documents</h2><p>{page.data && !page.pending && !page.error ?
        `${page.data.items.length} on this page` : "Private to this organization"}</p></div>
        <button type="button" onClick={page.reset} disabled={page.pending}><Icon name="refresh" />Refresh</button></div>
      {page.pending && <Loading text="Loading policy documents…" />}
      {page.error !== undefined && <ReadProblem error={page.error} retry={page.refresh} />}
      {!page.pending && !page.error && page.data && (page.data.items.length ? <ul className="kn-table" aria-label="Documents">
        <li className="kn-table-labels" aria-hidden="true"><span>Document</span><span>Current publication</span><span>Latest version</span><span>Updated</span></li>
        {page.data.items.map(doc => <li className="kn-table-row" key={doc.id}>
          <div><Link className="kn-row-title" href={`${url}/documents/${doc.id}`}>{doc.title}</Link><small>{label(doc.policy_scope)} · {publication(doc.state)}</small></div>
          <div><span className="kn-cell-label">Current publication</span>{doc.current_version ? <>
            <VersionLink url={`${url}/documents/${doc.id}`} version={doc.current_version.id}>Version {doc.current_version.version_number}</VersionLink>
            <small>{doc.current_version.locale}</small></> : <span className="fd-muted">None</span>}</div>
          <div><span className="kn-cell-label">Latest version</span>{doc.latest_version ? <>
            <VersionLink url={`${url}/documents/${doc.id}`} version={doc.latest_version.id}>Version {doc.latest_version.version_number}</VersionLink>
            <small>{label(doc.latest_version.processing_state)} · {doc.latest_version.locale}</small></> : <span className="fd-muted">None</span>}</div>
          <div><span className="kn-cell-label">Updated</span><time dateTime={doc.updated_at}>{when(doc.updated_at)}</time></div>
        </li>)}
      </ul> : <Empty title={page.page ? "No documents on this page" : "No policy documents yet"}>Upload a source to build your organization’s knowledge library.</Empty>)}
      <Pager paging={page} />
    </section>
    {upload && <UploadDialog path={`${api}/documents`} close={() => setUpload(false)} denied={denied} accepted={result => {
      setAccepted(result); setUpload(false); page.reset();
    }} />}
  </>;
}

function Versions({ api, url, denied }: { api: string; url: string; denied: () => void }) {
  const page = usePage<Version>(`${api}/versions`, { limit: 8 });
  useKnowledgeAuthority(page.error, denied);
  return <section className="fd-panel kn-panel" aria-labelledby="version-history">
    <div className="kn-section-head"><h2 id="version-history">Version history</h2><button type="button" onClick={page.reset}>Refresh versions</button></div>
    {page.pending && <Loading text="Loading version history…" />}
    {page.error !== undefined && <ReadProblem error={page.error} retry={page.refresh} />}
    {!page.pending && !page.error && page.data && (page.data.items.length ? <ul className="kn-version-list">
      {page.data.items.map(version => <li key={version.id}><div><VersionLink url={url} version={version.id}>
        Version {version.version_number}</VersionLink><small>{version.source_name ?? "Source file"} · {version.locale} · {when(version.created_at)}</small></div>
        <div className="kn-actions"><span className="kn-state" data-state={version.processing_state}>{label(version.processing_state)}</span>
          <PublicationChip state={version.publication_state} /></div></li>)}
    </ul> : <Empty title="No versions on this page" />)}
    <Pager paging={page} />
  </section>;
}

function Chunks({ path, denied }: { path: string; denied: () => void }) {
  const page = usePage<Chunk>(path, { limit: 4 });
  useKnowledgeAuthority(page.error, denied);
  return <section className="fd-panel kn-panel" aria-labelledby="chunk-title">
    <div className="kn-section-head"><h2 id="chunk-title">Extracted text</h2><button type="button" onClick={page.reset}>Refresh preview</button></div>
    <p className="fd-muted">Private parser output. Offsets refer to normalized text. Publication and citation validity are checked separately.</p>
    {page.pending && <Loading text="Loading extracted chunks…" />}
    {page.error !== undefined && <ReadProblem error={page.error} retry={page.refresh} />}
    {!page.pending && !page.error && page.data && (page.data.items.length ? <ol className="kn-chunks">
      {page.data.items.map(chunk => <li key={chunk.id}><div className="kn-section-head"><h3>Chunk {chunk.ordinal}</h3><span>{sourceLabel(chunk)}</span></div>
        <p className="kn-excerpt" dir="auto">{chunk.content}</p><small>Normalized offsets {chunk.source_start}–{chunk.source_end}</small>
        <details><summary>Chunk checksum</summary><code>{chunk.checksum}</code></details></li>)}
    </ol> : <Empty title="No extracted chunks on this page" />)}
    <Pager paging={page} />
  </section>;
}

export function KnowledgeDocument({ api, url, documentId, versionId, denied }: {
  api: string; url: string; documentId: string; versionId?: string; denied: () => void;
}) {
  const { org, csrf, expire } = useScope();
  const path = `${api}/documents/${documentId}`;
  const pageUrl = `${url}/documents/${documentId}`;
  const versionPath = versionId ? `${path}/versions/${versionId}` : null;
  const document = useRead<Document>(path, documentRecord);
  const version = useRead<Version>(versionPath, versionRecord);
  const profile = useRead<Profile>(versionPath ? `${api}/profile` : null, validProfile);
  const [history, setHistory] = useState(0);
  const [upload, setUpload] = useState(false);
  const [preview, setPreview] = useState(false);
  const [confirmation, setConfirmation] = useState<"publish" | "withdraw" | "index">();
  const [accepted, setAccepted] = useState<Accepted>();
  const [indexJob, setIndexJob] = useState<string>();
  const [feedback, setFeedback] = useState<{ text: string; tone: "success" | "error" | "info" }>();
  const [unconfirmed, setUnconfirmed] = useState(false);
  const action = useAction();
  const refreshDocument = document.refresh, refreshVersion = version.refresh, refreshProfile = profile.refresh;
  const refresh = useCallback(() => {
    refreshDocument(); refreshVersion(); refreshProfile(); setHistory(n => n + 1);
  }, [refreshDocument, refreshVersion, refreshProfile]);
  useKnowledgeAuthority(document.error, denied);
  useKnowledgeAuthority(version.error, denied);
  useKnowledgeAuthority(profile.error, denied);
  const doc = document.data?.id === documentId ? document.data : undefined;
  const current = version.data?.id === versionId && version.data?.document_id === documentId ? version.data : undefined;
  const busy = document.pending || version.pending || profile.pending;

  function mutate() {
    if (!doc || !confirmation || busy || (confirmation !== "withdraw" && !current)) return;
    const operation = confirmation;
    void action.run(async active => {
      setFeedback(undefined);
      setUnconfirmed(false);
      try {
        if (operation === "index") {
          const { data, location } = await request<Schema<"IndexAccepted">>(`${api}/versions/${versionId}/reindex`,
            { method: "POST", csrf, validate: indexAccepted });
          if (location !== `/api/v1${orgPath(org.slug)}/jobs/${data.job_id}`) throw new RequestError(0, "invalid_response");
          if (active()) {
            setIndexJob(data.job_id);
            setFeedback({ text: "Indexing accepted. Completion will appear in the durable job status.", tone: "success" });
          }
        } else {
          await request<void>(operation === "publish" ? `${versionPath}/publish` : path,
            { method: operation === "publish" ? "POST" : "DELETE", csrf });
          notifyEvidenceChange(org.slug);
          if (active()) setFeedback({ text: operation === "publish" ? "Publication confirmed." : "Withdrawal confirmed. This document is no longer eligible for retrieval.", tone: "success" });
        }
      } catch (reason) {
        if (!active()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) { denied(); return; }
        const conflict = operation === "publish" ? "Publication was rejected. Review processing, effective dates, and active profile compatibility." :
          operation === "index" ? "Indexing was rejected. Verify this is a staged version of an active document." : "Withdrawal was rejected. Review the current document state.";
        const unknown = uncertain(reason) && !(reason instanceof RequestError && reason.code === "embedding_unavailable");
        setUnconfirmed(unknown);
        setFeedback({ text: unknown ?
          "The outcome could not be confirmed. Review the refreshed server state before trying again." : knowledgeError(reason, conflict), tone: "error" });
      } finally {
        if (active()) { setConfirmation(undefined); refresh(); }
      }
    });
  }

  if (forbidden(document.error) || forbidden(version.error) || forbidden(profile.error)) {
    return <ReadProblem error={document.error ?? version.error ?? profile.error} />;
  }
  if (!doc || document.error || (versionId && (!current || version.error))) return <>
    <Link href={url}>← Knowledge library</Link>
    <section className="fd-panel kn-panel">{document.error || version.error ?
      <ReadProblem error={document.error ?? version.error} retry={refresh} /> : <Loading text="Loading the document…" />}</section>
  </>;
  const activeProfile = profile.data?.active_profile;
  const semanticNeeded = !!activeProfile && activeProfile !== OFFLINE;
  const canPublish = current?.processing_state === "staged" && current.publication_state === "unpublished" &&
    doc.state === "active" && !!activeProfile && !profile.error && (!semanticNeeded || current.semantic_index_ready === true);
  const canIndex = current?.processing_state === "staged" && doc.state === "active" &&
    (current.publication_state === "current" || current.publication_state === "unpublished");
  const ingest = current?.ingest_job_id;
  const index = current?.index_job_id ?? indexJob;

  return <>
    <nav className="kn-breadcrumb" aria-label="Knowledge location"><Link href={url}>Library</Link><span aria-hidden="true">/</span>
      {current ? <><Link href={pageUrl}>{doc.title}</Link><span aria-hidden="true">/</span><span>Version {current.version_number}</span></> : <span>{doc.title}</span>}
    </nav>
    <header className="kn-page-head"><div><h1>{current ? `${doc.title} · Version ${current.version_number}` : doc.title}</h1>
      <p>{label(doc.policy_scope)} policy{current ? ` · ${current.locale}` : ""}</p></div>
      <div className="kn-actions"><button type="button" onClick={refresh} disabled={busy}><Icon name="refresh" />Refresh</button>
        {!current && doc.state === "active" && <button type="button" className="fd-primary" disabled={busy}
          onClick={() => { setAccepted(undefined); setUpload(true); }}><Icon name="plus" />Upload version</button>}</div></header>
    {feedback && <Notice tone={feedback.tone}>{feedback.text}</Notice>}
    {unconfirmed && !busy && !profile.error && <div className="kn-actions"><button type="button" onClick={() => setUnconfirmed(false)}>I reviewed the current state</button></div>}
    {accepted && <Notice tone="success">Replacement accepted. The current publication remains in place. <VersionLink url={pageUrl}
      version={accepted.version_id}>Open processing status</VersionLink></Notice>}
    {busy && <Loading text="Refreshing current document state…" />}
    <div className="kn-detail-grid">
      <article className="fd-panel kn-panel"><div className="kn-section-head"><h2>{current ? "Version details" : "Document overview"}</h2>
        {!busy && <PublicationChip state={current?.publication_state ?? doc.state} />}</div>
        {!busy && <><dl className="kn-facts">
          <div><dt>Current publication</dt><dd>{doc.current_version ? <VersionLink url={pageUrl} version={doc.current_version.id}>
            Version {doc.current_version.version_number} · {doc.current_version.locale}</VersionLink> : "None"}</dd></div>
          <div><dt>{current ? "Created" : "Updated"}</dt><dd>{when(current?.created_at ?? doc.updated_at)}</dd></div>
          {doc.withdrawn_at && <div><dt>Withdrawn</dt><dd>{when(doc.withdrawn_at)}</dd></div>}
          {current && <><div><dt>Source</dt><dd>{current.source_name ?? "Source file"} · {current.mime_type} · {current.source_bytes.toLocaleString()} bytes</dd></div>
            <div><dt>Processing</dt><dd><span className="kn-state" data-state={current.processing_state}>{label(current.processing_state)}</span></dd></div>
            <div><dt>Effective interval</dt><dd>{effectiveLabel(current.effective_from, current.effective_until)}</dd></div>
            {current.published_at && <div><dt>Published</dt><dd>{when(current.published_at)}</dd></div>}
            <div><dt>Parser / chunker</dt><dd>{current.parser_revision} / {current.chunk_revision}</dd></div>
            <div><dt>Ingestion profile</dt><dd>{profileName(current.embedding_profile)}</dd></div>
            <div><dt>Local semantic index</dt><dd>{current.semantic_index_ready ? "Compatible index verified" : "Compatible index not confirmed"}</dd></div>
            <div><dt>Active retrieval profile</dt><dd>{activeProfile && !profile.error ? profileName(activeProfile) : "Unavailable"}</dd></div></>}
        </dl>{current && <details className="kn-identifiers"><summary>Immutable version references</summary><dl className="kn-facts">
          <div><dt>Version ID</dt><dd><code>{current.id}</code></dd></div><div><dt>Source SHA-256</dt><dd><code>{current.source_checksum}</code></dd></div>
        </dl></details>}</>}
      </article>
      <aside className="fd-panel kn-panel kn-operations"><h2>{current ? "Version actions" : "Document actions"}</h2>
        {current ? <><p className="fd-muted">The server checks the effective interval and active profile before publication.</p>
          {profile.error !== undefined && <ReadProblem error={profile.error} retry={refreshProfile} />}
          <button type="button" className="fd-primary" disabled={busy || action.busy || unconfirmed || !canPublish} onClick={() => setConfirmation("publish")}>Review publication</button>
          <button type="button" disabled={busy || action.busy || unconfirmed || !canIndex || !!index || profile.data?.semantic_available !== true}
            onClick={() => setConfirmation("index")}>Queue semantic re-index</button>
          <button type="button" disabled={busy || !versionPath || current.processing_state !== "staged"}
            aria-expanded={preview} onClick={() => setPreview(value => !value)}>{preview ? "Hide extracted chunks" : "Inspect extracted chunks"}</button>
          {semanticNeeded && !current.semantic_index_ready && <p className="fd-muted">The active profile requires a compatible semantic index before publication.</p>}
          {current.processing_state === "failed" && <p className="fd-muted">This version cannot be published. Review the ingestion job and upload a corrected replacement.</p>}
          {profile.data && !profile.data.semantic_available && <p className="fd-muted">The local semantic provider is unavailable.</p>}</> :
          <><p className="fd-muted">Withdraw this policy from current retrieval while preserving its version history.</p>
            <button type="button" className="kn-danger" disabled={busy || action.busy || unconfirmed || doc.state !== "active"} onClick={() => setConfirmation("withdraw")}>Withdraw document</button></>}
      </aside>
    </div>
    {current && ingest && <JobMonitor key={ingest} id={ingest} documentId={doc.id} version={current.id} kind="source" completed={refresh} denied={denied} />}
    {current && index && <JobMonitor key={index} id={index} documentId={doc.id} version={current.id} kind="index" completed={refresh} denied={denied} />}
    {current && preview && versionPath && <Chunks path={`${versionPath}/chunks`} denied={denied} />}
    <Versions key={history} api={path} url={pageUrl} denied={denied} />
    {upload && <UploadDialog doc={doc} path={`${path}/versions`} denied={denied} close={() => setUpload(false)} accepted={result => {
      setAccepted(result); setUpload(false); refresh();
    }} />}
    {confirmation && <Dialog title={confirmation === "publish" ? "Confirm publication" : confirmation === "withdraw" ? "Confirm withdrawal" : "Queue semantic re-index"}
      close={() => { if (!action.busy) setConfirmation(undefined); }}>
      {confirmation === "publish" && current && <><p>Version {current.version_number} of <strong>{doc.title}</strong> will become current.</p>
        <dl className="kn-facts kn-dialog-facts"><div><dt>Current publication</dt><dd>{doc.current_version ? `Version ${doc.current_version.version_number} will be superseded` : "No current publication"}</dd></div>
          <div><dt>Effective interval</dt><dd>{effectiveLabel(current.effective_from, current.effective_until)}</dd></div>
          <div><dt>Processing</dt><dd>{label(current.processing_state)}</dd></div>
          <div><dt>Compatibility</dt><dd>{semanticNeeded ? "Compatible semantic index verified" : "Offline ingestion profile"}</dd></div></dl></>}
      {confirmation === "withdraw" && <p>Withdraw <strong>{doc.title}</strong> from current retrieval? Historical source and version evidence are retained.</p>}
      {confirmation === "index" && current && <p>Use {profileName(SEMANTIC)} to index version {current.version_number}. This queues bounded work and leaves publication unchanged.</p>}
      <div className="fd-form-actions kn-dialog-actions"><button type="button" disabled={action.busy} onClick={() => setConfirmation(undefined)}>Cancel</button>
        <button type="button" className={confirmation === "withdraw" ? "kn-danger" : "fd-primary"} disabled={action.busy || busy} onClick={mutate}>
          {action.busy ? "Confirming…" : confirmation === "publish" ? "Publish version" : confirmation === "withdraw" ? "Confirm withdrawal" : "Queue indexing"}</button></div>
    </Dialog>}
  </>;
}
