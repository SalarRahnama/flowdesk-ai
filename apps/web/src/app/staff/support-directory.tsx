"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { orgPath, record, type Schema } from "../../lib/support-client";
import { dateTime, memberLabel, money } from "../../lib/support-format";
import { Chip, Empty, Icon, Loading, Notice, Pager, ReadProblem, usePage, useRead, useScope } from "./support-ui";

export function Directory({ section, id }: { section: "customers" | "orders" | "team"; id?: string }) {
  const { org } = useScope();
  const [submitted, setSubmitted] = useState("");
  const [entry, setEntry] = useState("");
  const customer = section === "customers";
  const title = section === "team" ? "Team" : customer ? "Customers" : "Orders";
  const base = `/staff/${org.slug}/${section}`;
  const api = `${orgPath(org.slug)}/${section}`;
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(entry.trim());
  }
  return <section className="fd-directory">
    <header className="fd-page-title"><div><h1>{title}</h1><p>{section === "team" ? "Staff memberships for the current organization." :
      customer ? "Look up contacts within your organization." : "Review order and shipment records from your organization."}</p></div>
      {id && <Link href={base} className="fd-button"><Icon name="back" /> Back to {title.toLowerCase()}</Link>}
    </header>
    {section === "team" ? <Team /> : id ? customer ? <CustomerDetail key={id} id={id} /> : <OrderDetails key={id} id={id} /> :
      <section className="fd-panel fd-directory-panel">
        <form className="fd-search" onSubmit={search}>
          <label htmlFor="directory-query">{customer ? "Contact email" : "Order number"}</label>
          <div className="fd-input-action"><input id="directory-query" type={customer ? "email" : "text"}
            maxLength={customer ? 254 : 48} placeholder={customer ? "name@example.com" : "e.g. SIM-1001"}
            value={entry} onChange={event => setEntry(event.target.value)} />
            <button type="submit" className="fd-primary"><Icon name="search" /> Look up</button>
            {submitted && <button type="button" className="fd-quiet" onClick={() => { setEntry(""); setSubmitted(""); }}>Clear</button>}
          </div>
        </form>
        {customer ? <CustomerList key={submitted} api={api} base={base} email={submitted} /> :
          <OrderList key={submitted} api={api} base={base} number={submitted} />}
      </section>}
  </section>;
}

function CustomerList({ api, base, email }: { api: string; base: string; email: string }) {
  const customers = usePage<Schema<"Customer">>(api, { email, limit: 15 });
  return <>
    {customers.pending && <Loading text="Loading customers…" />}
    {customers.error !== undefined && <ReadProblem error={customers.error} retry={customers.reset} />}
    {email && !!customers.data && (customers.data.items.length > 1 || !!customers.data.next_cursor) &&
      <Notice tone="info">More than one contact matches this email. Review each record before selecting a candidate.</Notice>}
    {customers.data?.items.length === 0 && <Empty title={email ? "No matching contacts" : "No customers yet"} />}
    {!!customers.data?.items.length && <ul className="fd-record-list">{customers.data.items.map(customer =>
      <li key={customer.id}><Link href={`${base}/${customer.id}`}><div><strong>{customer.display_name}</strong>
        <small>Customer {customer.id.slice(-6).toUpperCase()}</small></div><div><Chip value={customer.contact_status} /> <Chip value={customer.status} /><Icon name="next" /></div></Link></li>)}</ul>}
    <Pager paging={customers} />
  </>;
}

function CustomerDetail({ id }: { id: string }) {
  const { org } = useScope();
  const customer = useRead<Schema<"Customer">>(`${orgPath(org.slug)}/customers/${id}`);
  return <section className="fd-panel fd-padded">
    {customer.pending && <Loading text="Loading customer…" />}
    {customer.error !== undefined && <ReadProblem error={customer.error} retry={customer.refresh} unavailable="Customer unavailable." />}
    {customer.data && <><h2>{customer.data.display_name}</h2><dl className="fd-description">
      <div><dt>Record</dt><dd>{customer.data.id}</dd></div>
      <div><dt>Contact status</dt><dd><Chip value={customer.data.contact_status} /></dd></div>
      <div><dt>Customer status</dt><dd><Chip value={customer.data.status} /></dd></div>
    </dl><h3>Customer orders</h3><OrderList api={orgPath(org.slug) + "/orders"} base={`/staff/${org.slug}/orders`} customerId={id} /></>}
  </section>;
}

function OrderList({ api, base, number, customerId }: { api: string; base: string; number?: string; customerId?: string }) {
  const orders = usePage<Schema<"OrderView">>(api, { order_number: number, customer_id: customerId, limit: 15 });
  return <>
    {orders.pending && <Loading text="Loading orders…" />}
    {orders.error !== undefined && <ReadProblem error={orders.error} retry={orders.reset} />}
    {orders.data?.items.length === 0 && <Empty title={number ? "No matching orders" : "No orders to show"} />}
    {!!orders.data?.items.length && <ul className="fd-record-list">{orders.data.items.map(order => <li key={order.id}>
      <Link href={`${base}/${order.id}`}><div><strong>{order.order_number}</strong><small>{dateTime(order.created_at)}</small></div>
        <div><strong>{money(order.total_minor, order.currency, order.currency_exponent)}</strong> <Chip value={order.status} /><Icon name="next" /></div></Link>
    </li>)}</ul>}
    <Pager paging={orders} />
  </>;
}

function validOrder(value: unknown) {
  return record(value) && typeof value.id === "string" && typeof value.order_number === "string" &&
    typeof value.total_minor === "string" && /^\d+$/.test(value.total_minor) &&
    typeof value.currency === "string" && typeof value.currency_exponent === "number" &&
    Array.isArray(value.items) && value.items.every(record) && Array.isArray(value.fulfillments) && value.fulfillments.every(record);
}

export function OrderDetails({ id, compact = false }: { id: string; compact?: boolean }) {
  const { org } = useScope();
  const order = useRead<Schema<"OrderDetail">>(`${orgPath(org.slug)}/orders/${id}`, validOrder);
  const data = order.data;
  return <section className={compact ? "fd-order-evidence" : "fd-panel fd-padded"} aria-label="Order details">
    {order.pending && <Loading text="Loading order details…" />}
    {order.error !== undefined && <ReadProblem error={order.error} retry={order.refresh} unavailable="Order unavailable." />}
    {data && <>
      <div className="fd-detail-heading"><h2>{data.order_number}</h2><Chip value={data.status} /></div>
      <p className="fd-muted">Internal order evidence</p>
      <dl className="fd-description"><div><dt>Total</dt><dd>{money(data.total_minor, data.currency, data.currency_exponent)}</dd></div>
        <div><dt>Customer</dt><dd><Link href={`/staff/${org.slug}/customers/${data.customer_id}`}>View customer record</Link></dd></div></dl>
      <h3>Fulfillment</h3>
      {data.fulfillments.length ? <ul className="fd-evidence-list">{data.fulfillments.map(shipment => <li key={shipment.id}>
        <Chip value={shipment.status} /><span>{shipment.carrier || "Carrier unavailable"}</span>
        {shipment.tracking_ref && <span>Tracking {shipment.tracking_ref}</span>}
        <small>Observed <time dateTime={shipment.observed_at}>{dateTime(shipment.observed_at)}</time> UTC</small>
      </li>)}</ul> : <p className="fd-muted">No fulfillment records were returned.</p>}
      {data.fulfillments_truncated && <p className="fd-muted">Showing the first 50 fulfillment records.</p>}
      <h3>Order items</h3>
      {data.items.length ? <ul className="fd-evidence-list">{data.items.map(item => <li key={item.id}>
        <strong>{item.description}</strong><span>{item.sku} · Quantity {item.quantity}</span>
        <small>{money(item.unit_minor, data.currency, data.currency_exponent)} per item</small>
      </li>)}</ul> : <p className="fd-muted">No items were returned.</p>}
      {data.items_truncated && <p className="fd-muted">Showing the first 50 items.</p>}
    </>}
  </section>;
}

function Team() {
  const { org } = useScope();
  const team = usePage<Schema<"RosterMember">>(`${orgPath(org.slug)}/memberships`, { limit: 15 }, "after");
  return <section className="fd-panel fd-directory-panel fd-padded" aria-label="Team members">
    <h2>Memberships</h2><p className="fd-muted">Staff accounts are provisioned by an operator.</p>
    {team.pending && <Loading text="Loading members…" />}
    {team.error !== undefined && <ReadProblem error={team.error} retry={team.reset} />}
    {team.data?.items.length === 0 && <Empty title="No memberships to show" />}
    {!!team.data?.items.length && <ul className="fd-record-list">{team.data.items.map(member => <li key={member.id}>
      <div className="fd-record-row"><div><strong>{memberLabel(member.id, org.member_id)}</strong><small>{member.id}</small></div>
        <div><Chip value={member.role} /> <Chip value={member.status} />
          {member.grants.length > 0 && <small>{member.grants.join(", ")}</small>}</div></div></li>)}</ul>}
    <Pager paging={team} />
  </section>;
}
