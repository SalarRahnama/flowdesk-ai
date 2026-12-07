"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { effectiveLabel, evidenceChannel, knowledgeError, LOCALE, notifyEvidenceChange, OFFLINE, profileName, SCOPES, SEMANTIC, sourceLabel,
  uncertain, validCitation, validProfile, validRetrieval, when, type Citation } from "../../lib/knowledge-client";
import { request, RequestError, type Schema } from "../../lib/support-client";
import { label } from "../../lib/support-format";
import { useKnowledgeAuthority } from "./knowledge-management";
import { Dialog, Empty, Icon, Loading, Notice, ReadProblem, useAction, useRead, useScope } from "./support-ui";

type Profile = Schema<"ProfileState">;
type Retrieval = Schema<"Retrieval">;
type Query = Schema<"RetrievalRequest">;

function ProviderFacts({ profile, active }: { profile: string; active?: boolean }) {
  return <><div className="kn-section-head"><h2>{profileName(profile)}</h2>{active && <span className="kn-state" data-state="current">Active</span>}</div>
    <p>{profile === OFFLINE ? "Hash-based evidence retrieval for reproducible infrastructure tests. Similarity here does not reflect trained language meaning." :
      "Local multilingual semantic retrieval using Multilingual E5-small. CPU inference produces 384-dimensional vectors."}</p>
    <details className="kn-identifiers"><summary>Profile identity</summary><code>{profile}</code></details></>;
}

export function KnowledgeProfile({ api, url, denied }: { api: string; url: string; denied: () => void }) {
  const { csrf, expire, org } = useScope();
  const loaded = useRead<Profile>(`${api}/profile`, validProfile);
  useKnowledgeAuthority(loaded.error, denied);
  const [mode, setMode] = useState<"semantic" | "offline">();
  const [notice, setNotice] = useState<{ text: string; tone: "info" | "success" | "error" }>();
  const action = useAction();

  function apply() {
    if (!mode || loaded.pending || loaded.error) return;
    void action.run(async active => {
      setNotice(undefined);
      try {
        await request<void>(`${api}/profile`, { method: "POST", csrf, body: { mode } });
        notifyEvidenceChange(org.slug);
        if (active()) setNotice({ text: "Profile change confirmed. The current profile is shown below after refresh.", tone: "success" });
      } catch (reason) {
        if (!active()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) { denied(); return; }
        setNotice({ text: uncertain(reason) && !(reason instanceof RequestError && reason.code === "embedding_unavailable") ?
          "The change could not be confirmed. Check the refreshed active profile before trying again." : knowledgeError(reason,
            "Profile activation was rejected. Verify that every required current publication has compatible indexed evidence."), tone: "error" });
      } finally {
        if (active()) { setMode(undefined); loaded.refresh(); }
      }
    });
  }

  return <><header className="kn-page-head"><div><h1>Embedding profiles</h1><p>Choose the retrieval profile for this organization.</p></div>
    <button type="button" onClick={loaded.refresh} disabled={loaded.pending}><Icon name="refresh" />Refresh</button></header>
    {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
    {loaded.pending && <Loading text="Checking active profile and provider availability…" />}
    {loaded.error !== undefined && <ReadProblem error={loaded.error} retry={loaded.refresh} />}
    {!loaded.pending && !loaded.error && loaded.data && <div className="kn-profile-grid">
      <article className="fd-panel kn-panel"><ProviderFacts profile={OFFLINE} active={loaded.data.active_profile === OFFLINE} />
        {loaded.data.active_profile !== OFFLINE && <button type="button" onClick={() => setMode("offline")}>Review return to offline</button>}</article>
      <article className="fd-panel kn-panel"><ProviderFacts profile={loaded.data.semantic_profile} active={loaded.data.active_profile === SEMANTIC} />
        <dl className="kn-facts"><div><dt>Local provider</dt><dd>{loaded.data.semantic_available ? "Available" : "Unavailable"}</dd></div>
          <div><dt>Operator qualification evidence</dt><dd>{loaded.data.semantic_qualified ? "Verified by the server" : "Unavailable"}</dd></div></dl>
        <p className="fd-muted">Prepare compatible indexes on current policy versions before requesting activation. The server verifies corpus completeness.</p>
        <div className="kn-actions"><Link className="fd-button" href={url}>Review policy versions</Link>
          {loaded.data.active_profile !== SEMANTIC && <button type="button" className="fd-primary"
            disabled={!loaded.data.semantic_available || !loaded.data.semantic_qualified} onClick={() => setMode("semantic")}>Review semantic activation</button>}</div>
      </article>
    </div>}
    {mode && <Dialog title={mode === "semantic" ? "Activate semantic profile" : "Return to offline profile"}
      close={() => { if (!action.busy) setMode(undefined); }}>
      <p>{mode === "semantic" ? "The server will verify a complete compatible index. This changes retrieval for the entire organization." :
        "This explicitly changes organization-wide retrieval to the deterministic qualification profile. Existing documents and indexes are retained."}</p>
      <div className="fd-form-actions kn-dialog-actions"><button type="button" disabled={action.busy} onClick={() => setMode(undefined)}>Cancel</button>
        <button type="button" className="fd-primary" disabled={action.busy || loaded.pending} onClick={apply}>
          {action.busy ? "Confirming…" : mode === "semantic" ? "Activate semantic profile" : "Switch to offline profile"}</button></div>
    </Dialog>}
  </>;
}

const outcomes = {
  evidence: "Evidence found",
  no_eligible_policy: "No eligible current policy",
  insufficient_relevance: "Insufficient relevant evidence",
  budget_exhausted: "No whole excerpt fits the evidence budget",
  conflict: "Potential policy conflict",
} as const;

function CitationSource({ citation }: { citation: Citation }) {
  return <><div className="kn-citation-meta"><span>{label(citation.scope)}</span><span>{citation.locale}</span><span>{sourceLabel(citation)}</span>
    {typeof citation.similarity === "number" && <span>Cosine similarity {citation.similarity.toFixed(3)}</span>}
    {citation.conflict_key && <span>Conflict group {citation.conflict_key}</span>}</div>
    <p className="kn-excerpt" dir="auto">{citation.excerpt}</p></>;
}

function CitationDetail({ api, citation, close, invalidate, denied }: {
  api: string; citation: Citation; close: () => void; invalidate: () => void; denied: () => void;
}) {
  const { csrf, expire } = useScope();
  const [verified, setVerified] = useState<{ citation: Citation; at: string }>();
  const [problem, setProblem] = useState("");
  const [stale, setStale] = useState(false);
  const { busy, run } = useAction();

  const validate = useCallback(() => {
    void run(async current => {
      setVerified(undefined); setProblem("");
      const body: Schema<"CitationRequest"> = { scope: citation.scope, locale: citation.locale, profile: citation.profile,
        version_id: citation.version_id, evidence_id: citation.evidence_id, checksum: citation.checksum };
      try {
        const { data } = await request<Citation>(`${api}/citations/resolve`, { method: "POST", body, csrf, validate: validCitation });
        if (data.evidence_id !== citation.evidence_id || data.version_id !== citation.version_id ||
            data.checksum !== citation.checksum || data.profile !== citation.profile || data.document_id !== citation.document_id) {
          throw new RequestError(0, "invalid_response");
        }
        if (current()) setVerified({ citation: data, at: new Date().toISOString() });
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) { denied(); return; }
        if (reason instanceof RequestError && reason.status === 404) {
          setStale(true); invalidate();
          setProblem("Citation is stale or unavailable. The source may have been withdrawn, superseded or expired, or its profile may have changed.");
        } else {
          invalidate();
          setProblem(knowledgeError(reason, "The citation could not be verified. No verified excerpt is available."));
        }
      }
    });
  }, [api, citation, csrf, denied, expire, invalidate, run]);
  useEffect(validate, [validate]);
  return <Dialog title="Citation details" close={close}>
    {busy && <Loading text="Revalidating the citation with the server…" />}
    {problem && <Notice>{problem}</Notice>}
    {verified && <><h3>{verified.citation.title}</h3><div className="kn-citation-detail"><CitationSource citation={verified.citation} /></div>
      <dl className="kn-facts kn-dialog-facts"><div><dt>Last verified</dt><dd>{when(verified.at)}</dd></div>
        <div><dt>Document ID</dt><dd><code>{verified.citation.document_id}</code></dd></div>
        <div><dt>Immutable version</dt><dd><code>{verified.citation.version_id}</code></dd></div>
        <div><dt>Normalized offsets</dt><dd>{verified.citation.source_start}–{verified.citation.source_end}</dd></div>
        <div><dt>Excerpt SHA-256</dt><dd><code>{verified.citation.checksum}</code></dd></div></dl>
      <p className="fd-muted">This check confirms source validity at the time shown.</p></>}
    <div className="fd-form-actions kn-dialog-actions"><button type="button" onClick={close}>Close</button>
      {!stale && <button type="button" disabled={busy} onClick={validate}>Revalidate citation</button>}</div>
  </Dialog>;
}

export function KnowledgeRetrieval({ api, denied }: { api: string; denied: () => void }) {
  const { csrf, expire, org } = useScope();
  const profile = useRead<Profile>(`${api}/profile`, validProfile);
  useKnowledgeAuthority(profile.error, denied);
  const action = useAction();
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<Retrieval>();
  const [problem, setProblem] = useState("");
  const [detail, setDetail] = useState<Citation>();
  const [unavailable, setUnavailable] = useState<string[]>([]);
  const [retryAt, setRetryAt] = useState<number>();
  useEffect(() => {
    if (!retryAt) return;
    const timer = setTimeout(() => setRetryAt(undefined), Math.max(0, retryAt - Date.now()));
    return () => clearTimeout(timer);
  }, [retryAt]);
  const [recheck, setRecheck] = useState(false);
  const epoch = useRef(0);
  const [detailRevision, setDetailRevision] = useState(0);
  const refreshProfile = profile.refresh;
  useEffect(() => {
    if (typeof BroadcastChannel !== "function") return;
    const channel = new BroadcastChannel(evidenceChannel(org.slug));
    channel.onmessage = event => {
      if (event.data !== "changed") return;
      epoch.current++;
      setRecheck(true); setDetailRevision(revision => revision + 1);
      refreshProfile();
    };
    return () => channel.close();
  }, [org.slug, refreshProfile]);
  const invalidate = useCallback(() => {
    if (detail) setUnavailable(items => items.includes(detail.evidence_id) ? items : [...items, detail.evidence_id]);
  }, [detail]);
  const points = [...query].length;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (action.busy || retryAt) return;
    const form = new FormData(event.currentTarget);
    const scope = String(form.get("scope"));
    const locale = String(form.get("locale")).trim();
    const limit = Number(form.get("limit"));
    if (!query.trim() || points > 1000 || !LOCALE.test(locale) || !SCOPES.some(item => item === scope) ||
      !Number.isInteger(limit) || limit < 1 || limit > 8) { setProblem("Enter up to 1,000 characters, a valid locale and an evidence limit of 1–8."); return; }
    const body: Query = { query, locale, scope: scope as Query["scope"], limit, budget_tokens: 2500 };
    if (new TextEncoder().encode(JSON.stringify(body)).length > 4096) { setProblem("The UTF-8 request exceeds 4 KiB. Shorten the query and try again."); return; }
    const requestEpoch = epoch.current;
    void action.run(async active => {
      setDetail(undefined); setResult(undefined); setProblem(""); setUnavailable([]); setRecheck(false);
      try {
        const { data } = await request<Retrieval>(`${api}/retrievals`, { method: "POST", body, csrf, validate: validRetrieval });
        if (active() && epoch.current === requestEpoch) setResult(data);
      } catch (reason) {
        if (!active()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) { denied(); return; }
        if (reason instanceof RequestError) setRetryAt(reason.retryAt);
        setProblem(knowledgeError(reason, "Policy retrieval could not be confirmed. Try again shortly."));
      } finally {
        if (active()) profile.refresh();
      }
    });
  }

  const changed = !!result && !!profile.data && profile.data.active_profile !== result.profile;
  const evidence = changed ? undefined : result;
  return <><header className="kn-page-head"><div><h1>Policy retrieval</h1><p>Find applicable published excerpts and check their sources.</p></div></header>
    <div className="kn-search-layout">
      <section className="fd-panel kn-panel" aria-labelledby="policy-search-title">
        <div className="kn-section-head"><h2 id="policy-search-title">Search policies</h2></div>
        <form className="fd-form" onSubmit={submit} aria-busy={action.busy}>
          <fieldset className="kn-fields" disabled={action.busy}>
            <label>Policy question<textarea name="query" value={query} onChange={event => setQuery(event.target.value)} rows={5}
              dir="auto" placeholder="How long is a pickup order held?" aria-describedby="knowledge-query-size" required /></label>
            <small id="knowledge-query-size">{points.toLocaleString()} / 1,000 characters</small>
            <div className="kn-fields-pair"><label>Policy scope<select name="scope" defaultValue="shipping">
              {SCOPES.map(scope => <option key={scope} value={scope}>{label(scope)}</option>)}</select></label>
              <label>Locale<input name="locale" defaultValue="en" pattern={LOCALE.source} maxLength={5} required /></label></div>
            <label>Maximum excerpts<select name="limit" defaultValue="5">{Array.from({ length: 8 }, (_, i) => <option key={i + 1}>{i + 1}</option>)}</select></label>
          </fieldset>
          <button type="submit" className="fd-primary" disabled={action.busy || points > 1000 || !!retryAt}><Icon name="search" />{action.busy ? "Searching…" : "Search policies"}</button>
        </form>
        <div className="kn-active-profile"><span className="fd-muted">Current profile</span>
          {profile.error !== undefined ? <ReadProblem error={profile.error} retry={profile.refresh} /> : <strong>{profile.data ? profileName(profile.data.active_profile) : "Checking…"}</strong>}
          {profile.data?.active_profile === OFFLINE && <small>Deterministic qualification mode</small>}</div>
      </section>
      <section className="fd-panel kn-panel kn-results" aria-labelledby="policy-evidence-title">
        <div className="kn-section-head"><h2 id="policy-evidence-title">Policy evidence</h2></div>
        {action.busy && <Loading text="Checking applicable published policies…" />}
        {problem && <Notice>{problem}</Notice>}
        {recheck && <Notice tone="info">Published evidence or the active profile changed. Search again to check current sources.</Notice>}
        {changed && <Notice tone="info">The active profile changed. Search again to retrieve compatible evidence.</Notice>}
        {!action.busy && !problem && !result && <Empty title="Search for policy evidence">Use a specific question with the relevant scope and locale.</Empty>}
        {evidence && <>
          <div className="kn-result-head"><h3>{outcomes[evidence.status]}</h3><span>{evidence.count} {evidence.count === 1 ? "excerpt" : "excerpts"}</span></div>
          <p className="fd-muted">{profileName(evidence.profile)} · {evidence.budget_used} of {evidence.budget_limit} {evidence.budget_kind === "model_tokens" ? "model tokens" : "estimated tokens"}</p>
          {evidence.truncated && <p className="fd-muted">Result or evidence limits restricted this response.</p>}
          {evidence.status === "conflict" && <Notice tone="info">Potential policy conflict — review the relevant sources before relying on them.</Notice>}
          {evidence.status === "no_eligible_policy" && <p className="kn-result-note">No current publication matches the selected scope and locale.</p>}
          {evidence.status === "insufficient_relevance" && <p className="kn-result-note">Available policy evidence did not reach the relevance threshold.</p>}
          {evidence.status === "budget_exhausted" && <p className="kn-result-note">The service kept source excerpts whole. No excerpt fit this evidence budget.</p>}
          {!!evidence.citations.length && <ul className="kn-citations">{evidence.citations.map(citation => <li key={citation.evidence_id}>
            <div className="kn-section-head"><h3>{citation.title}</h3><button type="button" onClick={() => setDetail(citation)}>
              Inspect citation</button></div>
            {recheck || unavailable.includes(citation.evidence_id) ? <p className="kn-result-note">Excerpt unavailable. Revalidate the citation or search again.</p> :
              <><CitationSource citation={citation} /><p className="kn-citation-footer">Effective {effectiveLabel(citation.effective_from, citation.effective_until)}</p>
                <details><summary>Immutable source reference</summary><code>{citation.version_id}</code></details></>}
          </li>)}</ul>}
        </>}
      </section>
    </div>
    {detail && !changed && <CitationDetail key={`${detail.evidence_id}:${detailRevision}`} api={api} citation={detail} denied={denied} close={() => setDetail(undefined)}
      invalidate={invalidate} />}
  </>;
}
