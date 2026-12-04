"use client";

import { useEffect, useState, type FormEvent } from "react";
import type { components } from "../../lib/api.generated";

type Session = components["schemas"]["StaffSession"];
type Org = components["schemas"]["Organization"];
type OrgList = components["schemas"]["Organizations"];
type Csrf = components["schemas"]["Csrf"];

class ApiError extends Error {
  constructor(public status: number) {
    super("Staff API request failed");
  }
}

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, { ...options, cache: "no-store" });
  if (!response.ok) throw new ApiError(response.status);
  return response.status === 204 ? undefined as T : response.json();
}

function selectedFromUrl() {
  return new URLSearchParams(window.location.search).get("org") ?? "";
}

export function StaffWorkspace() {
  const [session, setSession] = useState<Session | null>(null);
  const [orgs, setOrgs] = useState<Org[]>([]);
  const [selected, setSelected] = useState("");
  const [current, setCurrent] = useState<Org | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [scopeError, setScopeError] = useState<{ slug: string; text: string } | null>(null);
  const userId = session?.user_id;
  const csrf = session?.csrf_token;

  useEffect(() => {
    const controller = new AbortController();
    const readSelection = () => setSelected(selectedFromUrl());
    const refresh = async () => {
      try {
        const options = { signal: controller.signal };
        const actor = await api<Session>("/auth/session", options);
        const memberships = await api<OrgList>("/organizations", options);
        if (!controller.signal.aborted) {
          setSession(actor);
          setOrgs(memberships.items);
        }
      } catch (reason) {
        if (controller.signal.aborted) return;
        setSession(null);
        setOrgs([]);
        setCurrent(null);
        if (!(reason instanceof ApiError && reason.status === 401)) {
          setMessage("Sign-in is temporarily unavailable.");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    readSelection();
    void refresh();
    window.addEventListener("popstate", readSelection);
    return () => {
      window.removeEventListener("popstate", readSelection);
      controller.abort();
    };
  }, []);

  useEffect(() => {
    if (!userId || !selected || !csrf) return;
    const controller = new AbortController();
    void api<void>("/auth/activity", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf },
      signal: controller.signal,
    })
      .then(() => api<Org>("/orgs/" + encodeURIComponent(selected), { signal: controller.signal }))
      .then((org) => {
        if (!controller.signal.aborted) {
          setScopeError(null);
          setCurrent(org);
        }
      })
      .catch((reason) => {
        if (controller.signal.aborted) return;
        if (reason instanceof ApiError && reason.status === 401) {
          setSession(null);
          setOrgs([]);
          setCurrent(null);
          setMessage("Your session expired. Sign in again.");
        } else {
          setCurrent(null);
          setScopeError({
            slug: selected,
            text: reason instanceof ApiError && reason.status === 404
              ? "Organization unavailable."
              : "Could not load the workspace.",
          });
        }
      });
    return () => controller.abort();
  }, [csrf, selected, userId]);

  function select(slug: string) {
    setCurrent(null);
    setScopeError(null);
    setSelected(slug);
    window.history.pushState(null, "", slug ? "/staff?org=" + encodeURIComponent(slug) : "/staff");
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const details = new FormData(form);
    setBusy(true);
    setMessage("");
    try {
      const proof = await api<Csrf>("/auth/csrf");
      const actor = await api<Session>("/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": proof.csrf_token },
        body: JSON.stringify({ email: details.get("email"), password: details.get("password") }),
      });
      const memberships = await api<OrgList>("/organizations");
      setOrgs(memberships.items);
      setSession(actor);
    } catch (reason) {
      setMessage(reason instanceof ApiError && reason.status === 429
        ? "Too many sign-in attempts. Try again later."
        : "Unable to sign in. Check your credentials and try again.");
    } finally {
      const password = form.elements.namedItem("password");
      if (password instanceof HTMLInputElement) password.value = "";
      setBusy(false);
    }
  }

  async function signOut() {
    if (!session) return;
    setBusy(true);
    setMessage("");
    try {
      await api<void>("/auth/logout", { method: "POST", headers: { "X-CSRF-Token": session.csrf_token } });
    } catch (reason) {
      if (!(reason instanceof ApiError && reason.status === 401)) {
        setMessage("Sign-out failed. Try again.");
        setBusy(false);
        return;
      }
    }
    setSession(null);
    setOrgs([]);
    select("");
    setBusy(false);
  }

  const visible = current?.slug === selected ? current : null;
  return (
    <section className="staff-card" aria-busy={loading || busy}>
      <h1>{session ? "Staff workspace" : "Staff sign-in"}</h1>
      {message && <p className="staff-error" role="alert">{message}</p>}
      {loading ? <p role="status">Checking your session…</p> : session ? (
        <>
          <p>Signed in as <strong>{session.email}</strong></p>
          <label htmlFor="organization">Organization</label>
          <select id="organization" value={selected} onChange={(event) => select(event.target.value)}>
            <option value="">Select an organization</option>
            {selected && !orgs.some((org) => org.slug === selected) &&
              <option value={selected}>Requested organization</option>}
            {orgs.map((org) => <option key={org.org_id} value={org.slug}>{org.name}</option>)}
          </select>
          {visible ? (
            <section aria-label="Active organization" className="staff-org">
              <h2>{visible.name}</h2>
              <p>{visible.role === "administrator" ? "Organization administrator" : "Support agent"}</p>
              <p>{visible.timezone}</p>
            </section>
          ) : selected ? (
            scopeError?.slug === selected
              ? <p className="staff-error" role="alert">{scopeError.text}</p>
              : <p role="status">Loading workspace…</p>
          ) : (
            <p>{orgs.length ? "Choose an organization to continue." : "No active organization memberships."}</p>
          )}
          <button type="button" onClick={signOut} disabled={busy}>Sign out</button>
        </>
      ) : (
        <form onSubmit={signIn}>
          <label htmlFor="email">Email address</label>
          <input id="email" name="email" type="email" autoComplete="username" required maxLength={254} />
          <label htmlFor="password">Password</label>
          <input id="password" name="password" type="password" autoComplete="current-password" required maxLength={128} />
          <button type="submit" className="staff-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
      )}
    </section>
  );
}
