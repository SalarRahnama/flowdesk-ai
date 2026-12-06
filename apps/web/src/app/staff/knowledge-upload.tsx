"use client";

import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { FILE_LIMIT, LOCALE, files, knowledgeError, uncertain, uploadMetadata, validUpload, when } from "../../lib/knowledge-client";
import { orgPath, request, RequestError, type Schema } from "../../lib/support-client";
import { Dialog, Notice, useAction, useScope } from "./support-ui";

type Attempt = { key: string; file: File; mime: string; metadata: string };
type Document = Schema<"KnowledgeDocument">;

function localNow() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function checkedUpload(form: HTMLFormElement, doc?: Document): Attempt {
  const data = new FormData(form);
  const file = data.get("source");
  if (!(file instanceof File) || !file.name) throw new Error("Choose a PDF, TXT or Markdown file.");
  const ext = file.name.split(".").pop()?.toLowerCase();
  if (!file.name.includes(".") || !ext || !Object.hasOwn(files, ext)) throw new Error("Choose a .pdf, .txt or .md file.");
  if (file.size === 0 || file.size > FILE_LIMIT) throw new Error("Choose a nonempty file of at most 10 MiB.");
  const mime = files[ext as keyof typeof files];
  if (file.type && file.type !== mime && !(ext === "md" && file.type === "text/plain")) {
    throw new Error("The selected file type does not match its extension.");
  }
  const title = (doc?.title ?? String(data.get("title") ?? "")).trim().normalize("NFC");
  const filename = file.name.normalize("NFC");
  if (!title || [...title].length > 160 || [...filename].length > 160 || /\p{C}/u.test(title + filename) ||
      filename.startsWith(".") || /[/\\:"<>|?*]/.test(filename)) throw new Error("Use a display title and a safe filename of up to 160 characters each.");
  const scope = doc?.policy_scope ?? String(data.get("scope"));
  const locale = String(data.get("locale") ?? "").trim();
  if (!LOCALE.test(locale) || !["shipping", "returns", "general"].includes(scope)) throw new Error("Choose a supported scope and locale such as en, en-US or fa.");
  const start = new Date(String(data.get("start") ?? ""));
  const endValue = String(data.get("end") ?? "");
  const end = endValue ? new Date(endValue) : null;
  if (!Number.isFinite(+start) || (end && (!Number.isFinite(+end) || end <= start))) {
    throw new Error("The effective end must be later than the start.");
  }
  const conflict = String(data.get("conflict") ?? "").trim();
  if (conflict && !/^[a-z0-9][a-z0-9-]{0,62}$/.test(conflict)) throw new Error("Use lowercase letters, digits and hyphens for the conflict group.");
  const metadata = uploadMetadata({ title, filename, scope, locale, effective_from: start.toISOString(),
    effective_until: end?.toISOString() ?? null, ...(conflict ? { conflict_key: conflict } : {}) });
  if (metadata.length > 2048) throw new Error("Use shorter title and filename values for the upload metadata limit.");
  return { file, key: crypto.randomUUID(), mime, metadata };
}

export function UploadDialog({ path, doc, close, accepted, denied }: {
  path: string; doc?: Document; close: () => void; accepted: (result: Schema<"AcceptedUpload">) => void; denied: () => void;
}) {
  const { org, csrf, expire } = useScope();
  const action = useAction();
  const uploadSignal = useRef<AbortController>(null);
  useLayoutEffect(() => () => uploadSignal.current?.abort(), []);
  const [attempt, setAttempt] = useState<Attempt>();
  const [problem, setProblem] = useState("");
  const [locked, setLocked] = useState(false);
  const [ambiguous, setAmbiguous] = useState(false);
  const [replace, setReplace] = useState(false);
  const [selected, setSelected] = useState("");
  const [retryAt, setRetryAt] = useState<number>();
  useEffect(() => {
    if (!retryAt) return;
    const timer = setTimeout(() => setRetryAt(undefined), Math.max(0, retryAt - Date.now()));
    return () => clearTimeout(timer);
  }, [retryAt]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (action.busy || retryAt) return;
    let active: Attempt;
    try { active = attempt ?? checkedUpload(event.currentTarget, doc); }
    catch (error) { setProblem((error as Error).message); return; }
    setAttempt(active);
    setProblem("");
    void action.run(async current => {
      const controller = new AbortController();
      uploadSignal.current = controller;
      try {
        const { data, location } = await request<Schema<"AcceptedUpload">>(path, {
          method: "POST", csrf, upload: active, signal: controller.signal, validate: validUpload,
        });
        if (location !== `/api/v1${orgPath(org.slug)}/jobs/${data.job_id}` || (doc && doc.id !== data.document_id)) {
          throw new RequestError(0, "invalid_response");
        }
        if (current()) accepted(data);
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) { denied(); return; }
        if (reason instanceof RequestError && reason.retryAt) setRetryAt(reason.retryAt);
        if (uncertain(reason)) {
          setAmbiguous(true);
          setProblem("Upload acceptance could not be confirmed. Retry the same upload to recover the original job. The selected file and submission key are preserved here.");
        } else if (reason instanceof RequestError && reason.status === 409) {
          setLocked(true);
          setProblem("The server reported a conflict for this upload. Review the current document before starting a separate submission.");
        } else {
          setProblem(knowledgeError(reason, "The upload was rejected. Review the file and try again."));
          if (!ambiguous && !(reason instanceof RequestError && reason.status === 429)) setAttempt(undefined);
        }
      } finally {
        if (uploadSignal.current === controller) uploadSignal.current = null;
      }
    });
  }

  function requestClose() {
    if (action.busy) return;
    if (attempt) { setReplace(true); return; }
    close();
  }

  return <Dialog title={doc ? "Upload replacement version" : "Upload a policy document"} close={requestClose}>
    <p className="kn-dialog-intro">{doc ? `Add an immutable version of ${doc.title}. Any current publication stays in place.` :
      "Upload a policy for private processing. Review and publish the staged version when it is ready."}</p>
    {problem && <Notice>{problem}</Notice>}
    {replace && <Notice tone="info">Clearing this form ends retry recovery. An accepted server job may still continue.
      <div className="kn-actions"><button type="button" onClick={close}>Close and discard retry</button>
        <button type="button" onClick={() => {
          setAttempt(undefined); setLocked(false); setAmbiguous(false); setReplace(false); setProblem(""); setRetryAt(undefined);
        }}>Start a separate upload</button><button type="button" onClick={() => setReplace(false)}>Keep original upload</button></div>
    </Notice>}
    <form className="fd-form" onSubmit={submit} aria-busy={action.busy}>
      <fieldset className="kn-fields" disabled={action.busy || !!attempt}>
        {!doc && <><label>Document title<input name="title" maxLength={160} required /></label>
          <label>Policy scope<select name="scope" defaultValue="general"><option value="general">General</option>
            <option value="shipping">Shipping</option><option value="returns">Returns</option></select></label></>}
        <label>Locale<input name="locale" defaultValue={doc?.latest_version?.locale ?? "en"} required maxLength={5} pattern={LOCALE.source} />
          <small>Use a language code such as en, en-US or fa.</small></label>
        <div className="kn-fields-pair"><label>Effective from<input name="start" type="datetime-local" defaultValue={localNow()} required /></label>
          <label>Effective until <small>(optional)</small><input name="end" type="datetime-local" /></label></div>
        {!doc && <label>Conflict group <small>(optional)</small><input name="conflict" maxLength={63} pattern="[a-z0-9][a-z0-9\-]{0,62}" />
          <small>Give policies that need joint review the same group.</small></label>}
        <label>Source file<input name="source" type="file" accept=".pdf,.txt,.md" required onChange={event => {
          const item = event.target.files?.[0]; setSelected(item ? `${item.name} · ${item.size.toLocaleString()} bytes` : "");
        }} /><small>PDF, UTF-8 TXT or Markdown, up to 10 MiB.</small></label>
        {selected && <p className="fd-muted" role="status">Selected {selected}</p>}
      </fieldset>
      <div className="fd-form-actions"><button type="button" onClick={requestClose} disabled={action.busy}>Cancel</button>
        <button type="submit" className="fd-primary" disabled={action.busy || locked || replace || !!retryAt}>
          {action.busy ? "Uploading…" : attempt ? "Retry same upload" : "Upload for processing"}</button></div>
      {action.busy && <p role="status">Uploading source. Waiting for the server to confirm acceptance.</p>}
      {retryAt && <p role="status">Retry available after {when(new Date(retryAt).toISOString())}.</p>}
    </form>
  </Dialog>;
}
