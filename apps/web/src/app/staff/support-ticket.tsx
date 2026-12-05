"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { RequestError, errorText, isUncertain, orgPath, pageResponse, record, request, ticketResponse,
  type Page, type Schema, type Ticket } from "../../lib/support-client";
import { bodyBytes, dateTime, label, memberLabel, priorities, statuses } from "../../lib/support-format";
import { Chip, Empty, Icon, Loading, Notice, Pager, ReadProblem, useAction, usePage, useRead, useScope } from "./support-ui";
import { OrderDetails } from "./support-directory";

type Timeline = "messages" | "notes" | "events";
type Message = Schema<"MessageView">;
type ReadTicket = ReturnType<typeof useRead<Ticket>>;
const tabs: Record<Timeline, string> = { messages: "Conversation", notes: "Internal notes", events: "History" };

export function TicketWorkspace({ ticketId, refreshList }: { ticketId: string; refreshList: () => void }) {
  const { org } = useScope();
  const endpoint = `${orgPath(org.slug)}/tickets/${ticketId}`;
  const detail = useRead<Ticket>(endpoint, ticketResponse);
  const base = `/staff/${org.slug}/inbox`;
  if (!detail.data) return <section className="fd-panel fd-padded fd-open-ticket">
    <Link href={base} className="fd-back"><Icon name="back" /> Back to tickets</Link>
    {detail.pending && <Loading text="Loading ticket…" />}
    {detail.error !== undefined && <ReadProblem error={detail.error} retry={detail.refresh} unavailable="Ticket unavailable." />}
  </section>;
  return <OpenTicket path={endpoint} detail={detail} ticket={detail.data} refreshList={refreshList} />;
}

function OpenTicket({ path, detail, ticket, refreshList }: {
  path: string; detail: ReadTicket; ticket: Ticket; refreshList: () => void;
}) {
  const { org } = useScope();
  const capabilities = org.support_capabilities;
  const [tab, setTab] = useState<Timeline>("messages");
  const [historyVersion, setHistoryVersion] = useState(0);
  const canReadConversation = capabilities.includes("messages:read");
  const messages = usePage<Message>(canReadConversation ? `${path}/messages` : null, { limit: 20 });
  const notes = usePage<Schema<"Note">>(capabilities.includes("notes:read") ? `${path}/notes` : null, { limit: 12 });
  const origin = useRead<Page<Message>>(canReadConversation ? `${path}/messages?limit=1` : null, pageResponse);
  const claim = origin.data?.items[0]?.claim;
  const sections = (Object.keys(tabs) as Timeline[]).filter(kind => capabilities.includes(({
    messages: "messages:read", notes: "notes:read", events: "events:read",
  } as const)[kind]));
  const active = sections.includes(tab) ? tab : sections[0];
  return <>
    <section className="fd-panel fd-open-ticket" aria-label="Ticket workspace">
      <header className="fd-ticket-header">
        <Link href={`/staff/${org.slug}/inbox`} className="fd-back"><Icon name="back" /> Back to tickets</Link>
        <div className="fd-crumb"><span>Ticket {ticket.id.slice(-8).toUpperCase()}</span><a href="#ticket-context">Ticket details</a></div>
        <h2>{ticket.subject}</h2><div className="fd-ticket-row-meta"><Chip value={ticket.status} /><Chip value={ticket.priority} />
          <span>{memberLabel(ticket.assignee_id, org.member_id)}</span><span className="fd-revision">Revision {ticket.revision}</span></div>
      </header>
      <nav className="fd-tabs" aria-label="Ticket views">{sections.map(kind => <button key={kind} type="button"
        aria-pressed={kind === active} onClick={() => setTab(kind)}>{tabs[kind]}</button>)}</nav>
      {active === "messages" && <section className="fd-timeline" aria-label="Conversation">
        {messages.pending && <Loading text="Loading conversation…" />}
        {messages.error !== undefined && <ReadProblem error={messages.error} retry={messages.reset} />}
        {messages.data?.items.length === 0 && <Empty title="No conversation yet">A recorded reply will appear here.</Empty>}
        {messages.data?.items.map(message => <article key={message.id} className="fd-message" data-direction={message.direction}>
          <header><span className="fd-avatar" aria-hidden="true">{message.direction === "inbound" ? "C" : "S"}</span>
            <div><strong>{message.direction === "inbound" ? "Customer message" : `Local reply · ${memberLabel(message.author_id, org.member_id)}`}</strong>
              <time dateTime={message.created_at}>{dateTime(message.created_at)} UTC</time></div>
            {message.direction === "outbound" && <span className="fd-delivery">Not delivered externally</span>}</header>
          <p>{message.body}</p>
        </article>)}
        <Pager paging={messages} />
      </section>}
      {active === "notes" && <section className="fd-timeline fd-notes" aria-label="Internal notes">
        <span className="fd-staff-only"><Icon name="lock" /> Staff only</span>
        {notes.pending && <Loading text="Loading internal notes…" />}
        {notes.error !== undefined && <ReadProblem error={notes.error} retry={notes.reset} />}
        {notes.data?.items.length === 0 && <Empty title="No internal notes yet" />}
        {notes.data?.items.map(note => <article key={note.id} className="fd-message fd-note">
          <header><span className="fd-avatar" aria-hidden="true"><Icon name="lock" /></span>
            <div><strong>{memberLabel(note.author_id, org.member_id)}</strong><time dateTime={note.created_at}>{dateTime(note.created_at)} UTC</time></div></header>
          <p>{note.body}</p>
        </article>)}
        <Pager paging={notes} />
      </section>}
      {active === "events" && <History key={historyVersion} path={`${path}/events`} />}
      {capabilities.includes("messages:write") && <div hidden={active !== "messages"}>
        <Composer kind="messages" path={path} records={messages} />
      </div>}
      {capabilities.includes("notes:write") && <div hidden={active !== "notes"}>
        <Composer kind="notes" path={path} records={notes} />
      </div>}
    </section>
    <aside id="ticket-context" className="fd-panel fd-ticket-context" aria-label="Ticket details">
      <details className="fd-context-disclosure" open>
      <summary className="fd-panel-title"><h2>Ticket details</h2></summary>
      <div className="fd-context-body">
        <TicketControls detail={detail} ticket={ticket} path={path} changed={() => {
          refreshList(); setHistoryVersion(value => value + 1);
        }} />
        <dl className="fd-description"><div><dt>Created</dt><dd><time dateTime={ticket.created_at}>{dateTime(ticket.created_at)} UTC</time></dd></div>
          <div><dt>Updated</dt><dd><time dateTime={ticket.updated_at}>{dateTime(ticket.updated_at)} UTC</time></dd></div></dl>
        <CustomerContext ticket={ticket} claim={claim} />
      </div>
      </details>
    </aside>
  </>;
}

function TicketControls({ detail, ticket, path, changed }: {
  detail: ReadTicket; ticket: Ticket; path: string; changed: () => void;
}) {
  const { org, csrf, expire, refreshScope } = useScope();
  const editable = org.support_capabilities.includes("tickets:update");
  const assignable = org.support_capabilities.includes("tickets:assign");
  const roster = usePage<Schema<"RosterMember">>(assignable ? `${orgPath(org.slug)}/memberships` : null, { limit: 20 }, "after");
  const [intention, setIntention] = useState<{ status?: Ticket["status"]; priority?: Ticket["priority"]; assignee?: string }>({});
  const [outcome, setOutcome] = useState<{ text: string; type: "error" | "success" | "review" } | null>(null);
  const write = useAction();
  const review = outcome?.type === "review";
  const blocked = detail.pending || !detail.etag || write.busy || review;
  const status = intention.status ?? ticket.status;
  const priority = intention.priority ?? ticket.priority;
  const assignee = intention.assignee ?? ticket.assignee_id ?? "";
  const options = roster.data?.items.filter(member => member.assignment_eligible === true) ?? [];
  function apply(field: "status" | "priority" | "assignee") {
    if (blocked) return;
    const body: Schema<"TicketEdit"> | Schema<"Assignment"> = field === "assignee" ? { assignee_id: assignee || null } :
      field === "status" ? { status } : { priority };
    const tag = detail.etag;
    void write.run(async current => {
      try {
        const { data } = await request<Ticket>(path + (field === "assignee" ? "/assignments" : ""), {
          method: field === "assignee" ? "POST" : "PATCH", body, csrf, etag: tag ?? undefined, validate: ticketResponse,
        });
        if (!current()) return;
        setIntention(previous => ({ ...previous, [field]: undefined }));
        setOutcome({ text: data.revision === ticket.revision ? "The selected value was already current." : "Ticket updated.", type: "success" });
        detail.refresh();
        changed();
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) refreshScope();
        if ((reason instanceof RequestError && (reason.status === 412 || reason.status === 428)) || isUncertain(reason)) {
          setOutcome({ text: reason instanceof RequestError && reason.status === 412 ? errorText(reason) :
            "The update could not be confirmed. Review the current ticket before another change.", type: "review" });
          detail.refresh();
          changed();
        } else setOutcome({ text: errorText(reason), type: "error" });
      }
    });
  }
  return <div className="fd-ticket-controls" aria-busy={write.busy}>
    {outcome && <Notice tone={outcome.type === "success" ? "success" : "error"}>{outcome.text}</Notice>}
    {review && <div className="fd-review"><p>Current values are shown above the controls. Your selections are preserved.</p>
      <button type="button" disabled={detail.pending || !detail.etag} onClick={() => setOutcome(null)}>Review current values</button></div>}
    {!editable && <dl className="fd-description"><div><dt>Status</dt><dd><Chip value={ticket.status} /></dd></div>
      <div><dt>Priority</dt><dd><Chip value={ticket.priority} /></dd></div></dl>}
    {editable && <>
      <label htmlFor="ticket-status">Status</label>
      <div className="fd-control-row"><select id="ticket-status" value={status} onChange={event => setIntention({ ...intention, status: event.target.value as Ticket["status"] })}>
        {statuses.map(value => <option key={value} value={value}>{label(value)}</option>)}</select>
        <button type="button" onClick={() => apply("status")} disabled={blocked}>Save status</button></div>
      <label htmlFor="ticket-priority">Priority</label>
      <div className="fd-control-row"><select id="ticket-priority" value={priority} onChange={event => setIntention({ ...intention, priority: event.target.value as Ticket["priority"] })}>
        {priorities.map(value => <option key={value} value={value}>{label(value)}</option>)}</select>
        <button type="button" onClick={() => apply("priority")} disabled={blocked}>Save priority</button></div>
    </>}
    <dl className="fd-description"><div><dt>Assigned to</dt><dd>{memberLabel(ticket.assignee_id, org.member_id)}</dd></div></dl>
    {assignable && <>
      <label htmlFor="ticket-assignee">Assignee</label>
      {roster.pending && <Loading text="Loading eligible staff…" />}
      {roster.error !== undefined && <ReadProblem error={roster.error} retry={roster.refresh} />}
      <div className="fd-control-row"><select id="ticket-assignee" value={assignee} onChange={event => setIntention({ ...intention, assignee: event.target.value })}>
        <option value="">Unassigned</option>
        {assignee && !options.some(member => member.id === assignee) && <option value={assignee} disabled>Current assignee unavailable</option>}
        {options.map(member => <option value={member.id} key={member.id}>
          {memberLabel(member.id, org.member_id)} · {member.role === "administrator" ? "Administrator" : "Support"}</option>)}
      </select><button type="button" onClick={() => apply("assignee")} disabled={blocked || roster.pending ||
        (!!assignee && !options.some(member => member.id === assignee))}>Save assignment</button></div>
      <Pager paging={roster} />
    </>}
  </div>;
}

function Composer({ kind, path, records }: {
  kind: "messages" | "notes"; path: string;
  records: { refresh: () => void; data?: unknown; error?: unknown; pending: boolean };
}) {
  const { csrf, expire, refreshScope } = useScope();
  const [draft, setDraft] = useState("");
  const [status, setStatus] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [unknown, setUnknown] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const write = useAction();
  const note = kind === "notes";
  const limit = note ? 2000 : 2800;
  const size = bodyBytes({ body: draft });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.trim() || size > 4096 || unknown) return;
    const body: Schema<"MessageCreate"> | Schema<"NoteCreate"> = { body: draft };
    void write.run(async current => {
      setStatus(null);
      try {
        await request(`${path}/${kind}`, { method: "POST", csrf, body,
          validate: v => record(v) && typeof v.id === "string" && typeof v.body === "string" });
        if (!current()) return;
        setDraft("");
        setStatus({ tone: "success", text: note ? "Internal note saved." : "Local reply recorded." });
        records.refresh();
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) refreshScope();
        const uncertain = isUncertain(reason);
        setUnknown(uncertain);
        setStatus({ tone: "error", text: uncertain ? "The result is unknown. Refresh the records and look for your entry before deciding whether to save it again." : errorText(reason) });
      }
    });
  }
  return <form className={`fd-composer ${note ? "fd-note-composer" : ""}`} onSubmit={submit} aria-busy={write.busy}>
    <label htmlFor={`${kind}-draft`}>{note ? "Add an internal note" : "Record a local reply"}</label>
    <p id={`${kind}-hint`} className="fd-muted">{note ? "Staff only" : "Not delivered externally"}</p>
    <textarea id={`${kind}-draft`} aria-describedby={`${kind}-hint ${kind}-size`} required maxLength={limit} rows={4}
      value={draft} onChange={event => setDraft(event.target.value)} disabled={write.busy} />
    {status && <Notice tone={status.tone}>{status.text}</Notice>}
    {unknown && (!reviewing || records.error !== undefined) && <button type="button" onClick={() => { records.refresh(); setReviewing(true);
      setStatus({ tone: "error", text: "Review the records before deciding whether to save this draft again." }); }}>Refresh saved records</button>}
    {unknown && reviewing && <button type="button" disabled={records.pending || !records.data || records.error !== undefined} onClick={() => {
      setUnknown(false); setReviewing(false);
    }}>I reviewed the saved records</button>}
    <div className="fd-form-actions"><small id={`${kind}-size`}>{size > 4096 ? "Request exceeds 4 KiB" : `${draft.length} / ${limit}`}</small>
      <button type="submit" className="fd-primary" disabled={write.busy || unknown || !draft.trim() || size > 4096}>
        {write.busy ? "Recording…" : note ? "Add internal note" : "Record reply"}</button></div>
  </form>;
}

function History({ path }: { path: string }) {
  const { org } = useScope();
  const history = usePage<Schema<"Event">>(path, { limit: 12 });
  const verbs: Record<string, string> = { created: "Ticket created", status_changed: "Status changed", priority_changed: "Priority changed", assignment_changed: "Assignment changed" };
  return <section className="fd-timeline" aria-label="Ticket history">
    {history.pending && <Loading text="Loading ticket history…" />}
    {history.error !== undefined && <ReadProblem error={history.error} retry={history.reset} />}
    {history.data?.items.length === 0 && <Empty title="No history to show" />}
    <ol className="fd-event-list">{history.data?.items.map(item => {
      const field = (value: string | null | undefined) => item.event_type === "assignment_changed" ?
        memberLabel(value ?? null, org.member_id) : value ? label(value) : "—";
      return <li key={item.id}><strong>{verbs[item.event_type] ?? label(item.event_type)}</strong>
        {item.event_type !== "created" && <p>{field(item.change.from)} → {field(item.change.to)}</p>}
        <small>{item.actor_id ? memberLabel(item.actor_id, org.member_id) : "No staff actor"} · Revision {item.ticket_revision} · {dateTime(item.created_at)} UTC</small></li>;
    })}</ol><Pager paging={history} />
  </section>;
}

function CustomerContext({ ticket, claim }: { ticket: Ticket; claim: Message["claim"] | undefined }) {
  const { org } = useScope();
  return <section className="fd-context-section">
    <h3>Customer context</h3>
    {ticket.customer_id ? <Link href={`/staff/${org.slug}/customers/${ticket.customer_id}`}>View linked customer</Link> : <Chip value="unverified" />}
    {claim && <dl className="fd-description"><div><dt>Claimed contact</dt><dd>{claim.contact}</dd></div>
      {claim.name && <div><dt>Claimed name</dt><dd>{claim.name}</dd></div>}
      {claim.order_number && <div><dt>Claimed order</dt><dd>{claim.order_number}</dd></div>}</dl>}
    {claim?.contact && org.support_capabilities.includes("customers:read") && <CandidateCustomers key={claim.contact} contact={claim.contact} />}
    {org.support_capabilities.includes("orders:read") && <CandidateOrders key={claim?.order_number ?? "none"} claim={claim?.order_number} />}
  </section>;
}

function CandidateCustomers({ contact }: { contact: string }) {
  const { org } = useScope();
  const [active, setActive] = useState(false);
  const directory = usePage<Schema<"Customer">>(active ? `${orgPath(org.slug)}/customers` : null, { email: contact, limit: 5 });
  return <div className="fd-candidates">
    <button type="button" onClick={() => active ? directory.reset() : setActive(true)} disabled={directory.pending}>Find contact matches</button>
    {directory.pending && <Loading text="Looking up contacts…" />}
    {directory.error !== undefined && <ReadProblem error={directory.error} retry={directory.reset} />}
    {directory.data?.items.length === 0 && <p className="fd-muted">No contact matches.</p>}
    {directory.data && (directory.data.items.length > 1 || directory.data.next_cursor) && <p className="fd-muted">Multiple candidates. Review each record.</p>}
    {directory.data?.items.map(customer => <Link key={customer.id} href={`/staff/${org.slug}/customers/${customer.id}`}>{customer.display_name}</Link>)}
    <Pager paging={directory} />
  </div>;
}

function CandidateOrders({ claim }: { claim?: string | null }) {
  const { org } = useScope();
  const [value, setValue] = useState(claim ?? "");
  const [submitted, setSubmitted] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const orders = useRead<Schema<"Page_OrderView_">>(submitted ? `${orgPath(org.slug)}/orders?order_number=${encodeURIComponent(submitted)}&limit=5` : null);
  function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = value.trim();
    setSelected(null);
    if (next === submitted) orders.refresh(); else setSubmitted(next);
  }
  return <section className="fd-candidates">
    <h3>Candidate order</h3><p className="fd-muted">Staff evidence only. A match does not verify ownership.</p>
    <form className="fd-form" onSubmit={find}>
      <label htmlFor="candidate-order">Order number</label><div className="fd-control-row">
        <input id="candidate-order" value={value} onChange={event => setValue(event.target.value)} required maxLength={48} />
        <button type="submit" disabled={orders.pending}>Find order</button></div>
    </form>
    {orders.pending && <Loading text="Looking up orders…" />}
    {orders.error !== undefined && <ReadProblem error={orders.error} retry={orders.refresh} />}
    {orders.data?.items.length === 0 && <p className="fd-muted">No matching order.</p>}
    {orders.data?.items.map(order => <button type="button" key={order.id} className="fd-candidate" aria-pressed={selected === order.id}
      onClick={() => setSelected(order.id)}>{order.order_number} <Chip value={order.status} /></button>)}
    {selected && <OrderDetails key={selected} id={selected} compact />}
  </section>;
}
