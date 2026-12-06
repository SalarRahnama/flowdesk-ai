"use client";

import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { RequestError, errorText, pageResponse, query, request, type Page, type Workspace } from "../../lib/support-client";
import { label } from "../../lib/support-format";

export const Scope = createContext<{
  org: Workspace; csrf: string; expire: () => void; refreshScope: () => void;
} | null>(null);

export function useScope() {
  const context = useContext(Scope);
  if (!context) throw new Error("Missing workspace scope");
  return context;
}

export function useRead<T>(path: string | null, validate?: (value: unknown) => boolean) {
  const context = useContext(Scope);
  const expire = context?.expire;
  const [generation, setGeneration] = useState(0);
  const [result, setResult] = useState<{ path: string; generation: number;
    response?: { data: T; etag: string | null }; error?: unknown } | null>(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal, validate }).then(response => {
      if (!controller.signal.aborted) setResult({ path, generation, response });
    }, error => {
      if (controller.signal.aborted) return;
      if (error instanceof RequestError && error.status === 401) expire?.();
      setResult({ path, generation, error });
    });
    return () => controller.abort();
  }, [path, generation, validate, expire]);
  const current = result?.path === path ? result : null;
  return { data: current?.response?.data, etag: current?.response?.etag, error: current?.error,
    pending: Boolean(path && current?.generation !== generation),
    refresh: useCallback(() => setGeneration(value => value + 1), []) };
}

export function usePage<T>(path: string | null, filters: Record<string, string | number | undefined> = {}, cursorName = "cursor") {
  const [cursors, setCursors] = useState<string[]>([]);
  const [page, setPage] = useState(0);
  const loaded = useRead<Page<T>>(path ? path + query({ ...filters, [cursorName]: cursors[page - 1] }) : null, pageResponse);
  const reset = () => { setCursors([]); setPage(0); loaded.refresh(); };
  return { ...loaded, page, reset, previous: () => setPage(current => Math.max(0, current - 1)), next: () => {
    if (loaded.data?.next_cursor && !loaded.pending) {
      const cursor = loaded.data.next_cursor;
      setCursors(current => [...current.slice(0, page), cursor]);
      setPage(page + 1);
    }
  } };
}

export function useAction() {
  const inFlight = useRef(false);
  const mounted = useRef(false);
  const generation = useRef(0);
  const [busy, setBusy] = useState(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; generation.current++; inFlight.current = false; };
  }, []);
  const run = useCallback(async (operation: (current: () => boolean) => Promise<void>) => {
    if (inFlight.current) return;
    const started = generation.current;
    const current = () => mounted.current && generation.current === started;
    inFlight.current = true;
    setBusy(true);
    try { await operation(current); }
    finally {
      if (current()) { inFlight.current = false; setBusy(false); }
    }
  }, []);
  return { busy, run };
}

const glyphs = {
  inbox: "M3 13V5h18v8l-3 6H6l-3-6zm0 0h5l2 3h4l2-3h5",
  customers: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-4m-6-8a4 4 0 1 1-8 0 4 4 0 0 1 8 0zm5-4a4 4 0 0 1 0 8",
  orders: "M3 7l9-4 9 4v10l-9 4-9-4zm0 0l9 4 9-4m-9 4v10M7 5l9 4",
  team: "M12 22c4-2 8-5 8-10V5l-8-3-8 3v7c0 5 4 8 8 10zm-3-10l2 2 4-5",
  knowledge: "M12 6c-3-3-6-3-10-2v15c4-1 7-1 10 2 3-3 6-3 10-2V4c-4-1-7-1-10 2zm0 0v15",
  status: "M2 12h5l3-7 4 13 3-6h5",
  plus: "M12 5v14M5 12h14",
  refresh: "M20 11a8 8 0 1 0-2 6m2-12v6h-6",
  back: "M20 12H4m7 7-7-7 7-7",
  next: "M4 12h16m-7-7 7 7-7 7",
  check: "M4 12l5 5L20 6",
  lock: "M6 11V8a6 6 0 0 1 12 0v3M5 11h14v10H5z",
  close: "m6 6 12 12M18 6 6 18",
  search: "M16 16l5 5m-4-11a7 7 0 1 1-14 0 7 7 0 0 1 14 0z",
} as const;

export function Icon({ name }: { name: keyof typeof glyphs }) {
  return <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={glyphs[name]} /></svg>;
}

export function Brand() {
  return <span className="fd-brand"><span className="fd-logo" aria-hidden="true"><i /><i /><i /></span>FlowDesk <span>AI</span></span>;
}

export function Chip({ value }: { value: string }) {
  return <span className="fd-chip" data-value={value}>{label(value)}</span>;
}

export function Notice({ children, tone = "error" }: { children: ReactNode; tone?: "error" | "info" | "success" }) {
  return <div className={`fd-notice ${tone}`} role={tone === "error" ? "alert" : "status"}>{children}</div>;
}

export function ReadProblem({ error, retry, unavailable }: { error: unknown; retry?: () => void; unavailable?: string }) {
  const missing = error instanceof RequestError && error.status === 404;
  return <Notice>{missing && unavailable ? unavailable : errorText(error)}
    {error instanceof RequestError && error.requestId && <small>Reference {error.requestId}</small>}
    {retry && <button type="button" className="fd-quiet" onClick={retry}>Try again</button>}</Notice>;
}

export function Loading({ text = "Loading…" }: { text?: string }) {
  return <p className="fd-loading" role="status"><span aria-hidden="true" />{text}</p>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="fd-empty"><span className="fd-empty-icon"><Icon name="inbox" /></span>
    <h3>{title}</h3>{children && <div>{children}</div>}</div>;
}

export function Pager({ paging }: { paging: { page: number; pending: boolean; data?: { next_cursor: string | null };
  previous: () => void; next: () => void } }) {
  if (!paging.page && !paging.data?.next_cursor) return null;
  return <nav className="fd-pager" aria-label="Pagination">
    <button type="button" onClick={paging.previous} disabled={!paging.page || paging.pending}>Previous</button>
    <span>Page {paging.page + 1}</span>
    <button type="button" onClick={paging.next} disabled={!paging.data?.next_cursor || paging.pending}>Next</button>
  </nav>;
}

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = ref.current;
    const opener = document.activeElement;
    element?.showModal();
    return () => { element?.close(); if (opener instanceof HTMLElement && opener.isConnected) opener.focus(); };
  }, []);
  return <dialog ref={ref} className="fd-dialog" aria-labelledby="dialog-title" onCancel={event => {
    event.preventDefault(); close();
  }}><div className="fd-dialog-head"><h2 id="dialog-title">{title}</h2>
    <button type="button" className="fd-icon-button" aria-label="Close dialog" onClick={close}><Icon name="close" /></button>
  </div>{children}</dialog>;
}
