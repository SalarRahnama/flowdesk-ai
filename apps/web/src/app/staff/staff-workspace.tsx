"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { RequestError, errorText, orgPath, record, request, sessionResponse, workspaceResponse,
  type Schema, type Workspace } from "../../lib/support-client";
import { Brand, Empty, Icon, Loading, Notice, ReadProblem, Scope, useAction, useRead } from "./support-ui";
import { Inbox } from "./support-inbox";
import { Directory } from "./support-directory";
import { KnowledgeWorkspace, knowledgeRoute } from "./knowledge-workspace";
import "../knowledge.css";

type Identity = { session: Schema<"StaffSession">; items: Schema<"Organization">[] };
const sections = ["inbox", "customers", "orders", "team", "knowledge"] as const;
const titles = { inbox: "Inbox", customers: "Customers", orders: "Orders", team: "Team", knowledge: "Knowledge" };
const orgSlug = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const inbox = (slug: string) => `/staff/${encodeURIComponent(slug)}/inbox`;

async function memberships(session: Identity["session"], signal?: AbortSignal): Promise<Identity> {
  const { data } = await request<Schema<"Organizations">>("/organizations", { signal,
    validate: v => record(v) && Array.isArray(v.items) && v.items.every(item => record(item) &&
      typeof item.slug === "string" && orgSlug.test(item.slug) && typeof item.name === "string") });
  return { session, items: data.items };
}

function AuthSurface({ children, privateView = false }: { children: React.ReactNode; privateView?: boolean }) {
  return <main className={privateView ? "fd-entry fd-private" : "fd-entry"} id="staff-content">
    <aside className="fd-entry-aside"><Brand /><div className="fd-entry-motif" aria-hidden="true"><i /><i /><i /></div>
      <div className="fd-entry-copy"><h2>Support operations</h2><p>Customer conversations, orders, and fulfillment in one staff workspace.</p></div>
      <Link href="/system/status"><Icon name="status" /> System status</Link>
    </aside>
    <section className="fd-entry-main"><div className="fd-entry-body"><div className="fd-entry-mobile-brand"><Brand /></div>{children}</div></section>
  </main>;
}

function Login({ signedIn, sessionChanged, message }: {
  signedIn: (identity: Identity) => void; sessionChanged: () => void; message: string;
}) {
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState("");
  const [retryAt, setRetryAt] = useState(0);
  const [cooldown, setCooldown] = useState(false);
  const action = useAction();
  useEffect(() => {
    if (!retryAt) return;
    const timer = setTimeout(() => setCooldown(false), Math.max(0, retryAt - Date.now()));
    return () => clearTimeout(timer);
  }, [retryAt]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const body: Schema<"Login"> = { email: String(fields.get("email")).trim(), password: String(fields.get("password")) };
    void action.run(async current => {
      setError("");
      try {
        const proof = await request<Schema<"Csrf">>("/auth/csrf", {
          validate: v => record(v) && typeof v.csrf_token === "string",
        });
        const { data } = await request<Identity["session"]>("/auth/login", {
          method: "POST", csrf: proof.data.csrf_token, body, validate: sessionResponse,
        });
        sessionChanged();
        const loaded = await memberships(data);
        if (current()) signedIn(loaded);
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 401) {
          setError("Unable to sign in. Check your credentials and try again.");
        } else {
          setError(errorText(reason, "Unable to sign in. Try again shortly."));
          if (reason instanceof RequestError && reason.retryAt) {
            setRetryAt(reason.retryAt);
            setCooldown(true);
          }
        }
      } finally {
        const password = form.elements.namedItem("password");
        if (password instanceof HTMLInputElement) password.value = "";
      }
    });
  }
  return <AuthSurface><h1>Staff sign-in</h1><p className="fd-muted">Sign in to your FlowDesk workspace.</p>
    {(error || message) && <Notice>{error || message}</Notice>}
    <form className="fd-form" onSubmit={submit} aria-busy={action.busy}>
      <label htmlFor="email">Email address</label>
      <input id="email" name="email" type="email" autoComplete="username" required maxLength={254} />
      <label htmlFor="password">Password</label>
      <div className="fd-password">
        <input id="password" name="password" type={visible ? "text" : "password"} autoComplete="current-password" required maxLength={128} />
        <button type="button" className="fd-quiet" aria-controls="password" onClick={() => setVisible(value => !value)}>{visible ? "Hide" : "Show"}<span className="fd-sr"> password</span></button>
      </div>
      <button type="submit" className="fd-primary" disabled={action.busy || cooldown}>{action.busy ? "Signing in…" : "Sign in"}</button>
    </form>
  </AuthSurface>;
}

export function StaffWorkspace() {
  const router = useRouter();
  const path = usePathname();
  const search = useSearchParams();
  const [, , routeOrg, routeSection, routeId, ...rest] = path.split("/");
  const slug = routeOrg || search.get("org") || "";
  const section = sections.find(item => item === (routeSection || "inbox"));
  const knowledge = section === "knowledge" ? knowledgeRoute([routeId, ...rest].filter(Boolean)) : null;
  const valid = (!slug || (slug.length <= 63 && orgSlug.test(slug))) && !!section && (section === "knowledge"
    ? !!knowledge : !rest.length && (!routeId || (uuid.test(routeId) && section !== "team")));
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [checking, setChecking] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [problem, setProblem] = useState<unknown>(null);
  const [message, setMessage] = useState("");
  const [departing, setDeparting] = useState<string | null>(null);
  const [locking, setLocking] = useState(false);
  const signOutAction = useAction();
  const scopeEpoch = useRef(0);
  const sessionChannel = useRef<BroadcastChannel>(null);
  if (departing && departing !== slug) setDeparting(null);
  const revalidate = useCallback(() => {
    scopeEpoch.current++;
    setIdentity(null);
    setDeparting(null);
    setLocking(false);
    setProblem(null);
    setChecking(true);
    setAttempt(value => value + 1);
  }, []);
  const sessionChanged = useCallback(() => sessionChannel.current?.postMessage("changed"), []);
  const expire = useCallback(() => {
    scopeEpoch.current++;
    setIdentity(null);
    setMessage("Your session expired. Sign in again.");
  }, []);
  useEffect(() => {
    const root = document.documentElement;
    const conceal = () => { root.dataset.flowdeskSessionHidden = "true"; };
    const recheck = () => {
      conceal();
      revalidate();
    };
    const visibility = () => {
      if (document.visibilityState === "hidden") conceal();
      else if (root.dataset.flowdeskSessionHidden) recheck();
    };
    const restore = (event: PageTransitionEvent) => { if (event.persisted) recheck(); };
    const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("flowdesk-staff-session") : null;
    sessionChannel.current = channel;
    if (channel) channel.onmessage = event => { if (event.data === "changed") recheck(); };
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", conceal);
    window.addEventListener("pageshow", restore);
    return () => {
      sessionChannel.current = null;
      channel?.close();
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", conceal);
      window.removeEventListener("pageshow", restore);
      delete root.dataset.flowdeskSessionHidden;
    };
  }, [revalidate]);
  useLayoutEffect(() => {
    if (!checking && document.visibilityState === "visible") delete document.documentElement.dataset.flowdeskSessionHidden;
  }, [checking, identity]);
  useEffect(() => {
    const controller = new AbortController();
    const epoch = scopeEpoch.current;
    const active = () => !controller.signal.aborted && epoch === scopeEpoch.current;
    request<Identity["session"]>("/auth/session", { signal: controller.signal, validate: sessionResponse })
      .then(({ data }) => memberships(data, controller.signal))
      .then(data => { if (active()) setIdentity(data); }, error => {
        if (active() && !(error instanceof RequestError && error.status === 401)) setProblem(error);
      }).finally(() => { if (active()) setChecking(false); });
    return () => controller.abort();
  }, [attempt]);

  function select(next: string) {
    setMessage("");
    if (slug && next !== slug) setDeparting(slug);
    else setDeparting(null);
    router.push(next ? inbox(next) : "/staff");
  }

  function signOut() {
    if (!identity) return;
    void signOutAction.run(async current => {
      scopeEpoch.current++;
      setLocking(true);
      setMessage("");
      try {
        await request<void>("/auth/logout", { method: "POST", csrf: identity.session.csrf_token });
      } catch (reason) {
        if (!(reason instanceof RequestError && reason.status === 401)) {
          if (current()) setMessage("Sign-out could not be confirmed. Retry sign-out to clear the session.");
          return;
        }
      }
      sessionChanged();
      if (current()) {
        setIdentity(null);
        setLocking(false);
        setDeparting(null);
        router.replace("/staff");
      }
    });
  }

  if (checking) return <AuthSurface><h1>Staff workspace</h1><Loading text="Checking your session…" /></AuthSurface>;
  if (problem && !identity) return <AuthSurface><h1>Staff workspace</h1><ReadProblem error={problem} retry={() => {
    setChecking(true); setProblem(null); setAttempt(value => value + 1);
  }} /></AuthSurface>;
  if (!identity) return <Login message={message} sessionChanged={sessionChanged} signedIn={data => {
    scopeEpoch.current++;
    setMessage("");
    setIdentity(data);
  }} />;
  if (locking) return <AuthSurface><h1>Staff workspace</h1>{message ? <Notice>{message}</Notice> : <Loading text="Signing out…" />}
    <button type="button" onClick={signOut} disabled={signOutAction.busy}>Sign out</button></AuthSurface>;

  const picker = <select aria-label="Organization" value={slug} onChange={event => select(event.target.value)}>
    <option value="">Select an organization</option>
    {slug && !identity.items.some(org => org.slug === slug) && <option value={slug}>Requested organization</option>}
    {identity.items.map(org => <option key={org.org_id} value={org.slug}>{org.name}</option>)}
  </select>;
  const logout = <button type="button" className="fd-quiet" onClick={signOut}>Sign out</button>;
  if (!slug || !valid || !identity.items.some(org => org.slug === slug)) return <AuthSurface privateView>
    <h1>Choose a workspace</h1><p className="fd-muted">Signed in as <strong>{identity.session.email}</strong></p>
    {slug && <Notice>Organization unavailable.</Notice>}
    <div className="fd-form"><label>Organization{picker}</label>
      {!identity.items.length && <p>No active organization memberships.</p>}{logout}</div>
  </AuthSurface>;
  if (departing === slug) return <AuthSurface><h1>Staff workspace</h1><Loading text="Switching organizations…" /></AuthSurface>;
  const staff = identity.session;
  return <Organization key={`${scopeEpoch.current}:${staff.user_id}:${slug}`} slug={slug} section={section} id={routeId}
    knowledge={knowledge}
    csrf={staff.csrf_token} email={staff.email} expire={expire} picker={picker} logout={logout} />;
}

function Organization({ slug, section, id, knowledge, csrf, email, expire, picker, logout }: {
  slug: string; section: typeof sections[number]; id?: string; csrf: string; email: string;
  knowledge: ReturnType<typeof knowledgeRoute>;
  expire: () => void; picker: React.ReactNode; logout: React.ReactNode;
}) {
  const info = useRead<Workspace>(orgPath(slug), workspaceResponse);
  const org = info.data?.slug === slug ? info.data : undefined;
  const { error } = info;
  const available = !!org;
  useEffect(() => {
    if (error instanceof RequestError && error.status === 401) expire();
  }, [error, expire]);
  useEffect(() => {
    if (!available) return;
    const controller = new AbortController();
    void request<void>("/auth/activity", { method: "POST", csrf, signal: controller.signal }).catch(reason => {
      if (!controller.signal.aborted && reason instanceof RequestError && reason.status === 401) expire();
    });
    return () => controller.abort();
  }, [available, csrf, expire]);
  const admin = org?.role === "administrator";
  const nav = org ? sections.filter(item => {
    if (item === "team") return org.capabilities.includes("members:read");
    if (item === "knowledge") return admin || org.support_capabilities.includes("tickets:read");
    return org.support_capabilities.includes(({ inbox: "tickets:read", customers: "customers:read", orders: "orders:read" } as const)[item]);
  }) : [];
  return <div className="fd-workspace fd-private">
    <a className="fd-skip" href="#staff-content">Skip to workspace</a>
    <aside className="fd-sidebar"><Link href="/staff" aria-label="FlowDesk workspace selection"><Brand /></Link>
      <nav aria-label="Workspace">{nav.map(item => <Link key={item} href={`/staff/${slug}/${item}${item === "knowledge" && !admin ? "/retrieval" : ""}`} aria-current={section === item ? "page" : undefined}>
        <Icon name={item} />{titles[item]}</Link>)}</nav>
      <Link className="fd-system" href="/system/status"><Icon name="status" /> System status</Link>
    </aside>
    <div className="fd-main-column">
      <header className="fd-topbar"><div><span className="fd-top-label">Workspace</span>
        {org && <h2>{org.name}</h2>}</div>
        <div className="fd-account">{picker}<div className="fd-account-text"><strong>{email}</strong>
          {org && <small>{org.role === "administrator" ? "Organization administrator" : "Support agent"}</small>}</div>{logout}</div>
      </header>
      <main className="fd-content" id="staff-content">
        {info.pending && !org && <Loading text="Loading workspace…" />}
        {info.error !== undefined && <ReadProblem error={info.error} retry={info.refresh} unavailable="Organization unavailable." />}
        {info.data && !org && <Notice>The requested workspace could not be verified.</Notice>}
        {org && <Scope.Provider value={{ org, csrf, expire, refreshScope: info.refresh }}>
          {!nav.includes(section) ? <Empty title="Access unavailable">Your organization membership does not allow this view.</Empty> :
            section === "knowledge" && knowledge ? <KnowledgeWorkspace key={knowledge.key} view={knowledge} /> :
            section === "inbox" ? <Inbox ticketId={id} /> :
            section !== "knowledge" && <Directory key={section} section={section} id={id} />}
        </Scope.Provider>}
      </main>
    </div>
  </div>;
}
