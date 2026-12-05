"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { RequestError, errorText, isUncertain, orgPath, request, ticketResponse,
  type Schema, type Ticket } from "../../lib/support-client";
import { dateTime, label, memberLabel, priorities, statuses } from "../../lib/support-format";
import { Chip, Dialog, Empty, Icon, Loading, Notice, Pager, ReadProblem, useAction, usePage, useScope } from "./support-ui";
import { TicketWorkspace } from "./support-ticket";

type Filters = { status: string; priority: string; assignment: string };

export function Inbox({ ticketId }: { ticketId?: string }) {
  const { org } = useScope();
  const [filter, setFilter] = useState<Filters>({ status: "", priority: "", assignment: "" });
  const [creation, setCreation] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const base = `/staff/${org.slug}/inbox`;
  const currentView = ticketId ?? "list";
  if (creation && creation !== currentView) setCreation(null);
  const refresh = () => setVersion(value => value + 1);
  return <section className="fd-inbox" data-detail={!!ticketId}>
    <header className="fd-page-title"><div><h1>Inbox</h1><p>Manage support requests across your workspace.</p></div>
      {org.support_capabilities.includes("tickets:create") && <button type="button" className="fd-primary" onClick={() => setCreation(currentView)}>
        <Icon name="plus" /> New ticket</button>}</header>
    <div className="fd-inbox-grid">
      <section className="fd-panel fd-ticket-collection" aria-label="Ticket collection">
        <div className="fd-panel-title"><h2>Tickets</h2>{!!ticketId && <Link className="fd-mobile-list fd-quiet" href={base}><Icon name="back" /> Back to tickets</Link>}</div>
        <div className="fd-filters">
          <div><label htmlFor="filter-status">Status</label><select id="filter-status" value={filter.status} onChange={event => setFilter({ ...filter, status: event.target.value })}>
            <option value="">All statuses</option>{statuses.map(value => <option key={value} value={value}>{label(value)}</option>)}
          </select></div>
          <div><label htmlFor="filter-priority">Priority</label><select id="filter-priority" value={filter.priority} onChange={event => setFilter({ ...filter, priority: event.target.value })}>
            <option value="">All priorities</option>{priorities.map(value => <option key={value} value={value}>{label(value)}</option>)}
          </select></div>
          <div><label htmlFor="filter-assignment">Assignment</label><select id="filter-assignment" value={filter.assignment} onChange={event => setFilter({ ...filter, assignment: event.target.value })}>
            <option value="">Any assignment</option><option value="mine">Assigned to me</option><option value="unassigned">Unassigned</option>
          </select></div>
        </div>
        <TicketList key={`${version}:${filter.status}:${filter.priority}:${filter.assignment}`} filter={filter} ticketId={ticketId} />
      </section>
      {ticketId ? <TicketWorkspace key={ticketId} ticketId={ticketId} refreshList={refresh} /> : <>
        <section className="fd-panel fd-inbox-placeholder"><Empty title="Select a ticket">Open a request to read the conversation and review its history.</Empty></section>
        <aside className="fd-panel fd-inbox-placeholder fd-context-placeholder"><Empty title="Ticket details">Status, assignment, and order evidence appear here when a ticket is open.</Empty></aside>
      </>}
    </div>
    {creation === currentView && <CreateTicket close={() => setCreation(null)} complete={() => { refresh(); setCreation(null); }} />}
  </section>;
}

function TicketList({ filter, ticketId }: { filter: Filters; ticketId?: string }) {
  const { org } = useScope();
  const page = usePage<Ticket>(orgPath(org.slug) + "/tickets", { limit: 10, status: filter.status,
    priority: filter.priority, assignee_id: filter.assignment === "mine" ? org.member_id : undefined,
    unassigned: filter.assignment === "unassigned" ? "true" : undefined });
  const base = `/staff/${org.slug}/inbox`;
  return <>
    <div className="fd-list-toolbar"><span>{page.data ? `${page.data.items.length} on this page` : "Ticket queue"}</span>
      <button type="button" className="fd-icon-button" aria-label="Refresh tickets" onClick={page.reset} disabled={page.pending}><Icon name="refresh" /></button></div>
    {page.pending && <Loading text={page.data ? "Refreshing tickets…" : "Loading tickets…"} />}
    {page.error !== undefined && <ReadProblem error={page.error} retry={page.reset} />}
    {page.data && !page.data.items.length && <Empty title={filter.status || filter.priority || filter.assignment ? "No matching tickets" : "No tickets yet"}>
      {filter.status || filter.priority || filter.assignment ? "Change a filter to broaden these results." : "New requests will appear here."}
    </Empty>}
    {page.data && <ul className="fd-ticket-list">{page.data.items.map(ticket => <li key={ticket.id}>
      <Link href={`${base}/${ticket.id}`} aria-current={ticket.id === ticketId ? "page" : undefined}>
        <div className="fd-ticket-row-heading"><strong>{ticket.subject}</strong><time dateTime={ticket.updated_at}>{dateTime(ticket.updated_at)}</time></div>
        <div className="fd-ticket-row-meta"><Chip value={ticket.status} /><Chip value={ticket.priority} />
          <span>{memberLabel(ticket.assignee_id, org.member_id)}</span></div>
        <small>{ticket.identity_state === "unverified" ? "Unverified contact" : `Customer ${ticket.customer_id?.slice(-6).toUpperCase() ?? "linked"}`}</small>
      </Link>
    </li>)}</ul>}
    <Pager paging={page} />
  </>;
}

function CreateTicket({ close, complete }: { close: () => void; complete: () => void }) {
  const { org, csrf, expire, refreshScope } = useScope();
  const router = useRouter();
  const write = useAction();
  const [error, setError] = useState("");
  const [unknown, setUnknown] = useState(false);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body: Schema<"TicketCreate"> = { subject: String(form.get("subject")).trim(),
      priority: form.get("priority") as Schema<"TicketCreate">["priority"] };
    if (!body.subject) { setError("Enter a subject."); return; }
    void write.run(async current => {
      setError("");
      try {
        const { data } = await request<Ticket>(orgPath(org.slug) + "/tickets", { method: "POST", csrf, body, validate: ticketResponse });
        if (current()) { complete(); router.push(`/staff/${org.slug}/inbox/${data.id}`); }
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 401) { expire(); return; }
        if (reason instanceof RequestError && reason.status === 403) refreshScope();
        const uncertain = isUncertain(reason);
        setUnknown(uncertain);
        setError(uncertain ? "The creation result is unknown. Close this form and review the inbox before creating another ticket." : errorText(reason));
      }
    });
  }
  return <Dialog title="New ticket" close={close}><form className="fd-form" onSubmit={submit} aria-busy={write.busy}>
    {error && <Notice>{error}</Notice>}
    <label htmlFor="new-subject">Subject</label><input id="new-subject" name="subject" required maxLength={240} />
    <label htmlFor="new-priority">Priority</label><select id="new-priority" name="priority" defaultValue="normal">
      {priorities.map(value => <option key={value} value={value}>{label(value)}</option>)}
    </select>
    <div className="fd-form-actions"><button type="button" onClick={close}>Close</button>
      <button type="submit" className="fd-primary" disabled={write.busy || unknown}>{write.busy ? "Creating…" : "Create ticket"}</button></div>
  </form></Dialog>;
}
