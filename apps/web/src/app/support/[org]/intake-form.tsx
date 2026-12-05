"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { RequestError, errorText, isUncertain, record, request, type Schema } from "../../../lib/support-client";
import { bodyBytes } from "../../../lib/support-format";
import { Brand, Icon, Notice, useAction } from "../../staff/support-ui";

type Fields = { name: string; email: string; order_number: string; subject: string; message: string };
const empty: Fields = { name: "", email: "", order_number: "", subject: "", message: "" };

function payload(fields: Fields): Schema<"Intake"> {
  return { name: fields.name.trim() || undefined, email: fields.email.trim(),
    order_number: fields.order_number.trim() || undefined, subject: fields.subject.trim(), message: fields.message.trim() };
}

export function IntakeForm({ org }: { org: string }) {
  const action = useAction();
  const [fields, setFields] = useState(empty);
  const [attempt, setAttempt] = useState<{ key: string; payload: string; fields: Fields } | null>(null);
  const [outcome, setOutcome] = useState<"ready" | "accepted" | "unknown" | "conflict">("ready");
  const [message, setMessage] = useState("");
  const [cooldown, setCooldown] = useState(0);
  useEffect(() => {
    if (!cooldown) return;
    const timer = setTimeout(() => setCooldown(0), Math.max(0, cooldown - Date.now()));
    return () => clearTimeout(timer);
  }, [cooldown]);
  const body = payload(fields);
  const size = bodyBytes(body);
  const serialized = JSON.stringify(body);
  const changed = !!attempt && attempt.payload !== serialized;
  const canSend = outcome !== "conflict" && !(outcome === "unknown" && changed);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSend || cooldown) return;
    if (size > 4096) { setMessage("Your request exceeds 4 KiB. Shorten the message and try again."); return; }
    if (!body.subject || !body.message) { setMessage("Enter a subject and describe what you need help with."); return; }
    void action.run(async current => {
      const key = attempt?.payload === serialized ? attempt.key : crypto.randomUUID();
      const unresolved = outcome === "unknown";
      setAttempt({ key, payload: serialized, fields });
      setMessage("");
      try {
        await request<Schema<"Accepted">>(`/intake/${encodeURIComponent(org)}`, {
          method: "POST", key, body,
          validate: v => record(v) && v.status === "accepted" && Object.keys(v).length === 1,
        });
        if (current()) { setFields(empty); setAttempt(null); setOutcome("accepted"); }
      } catch (reason) {
        if (!current()) return;
        if (reason instanceof RequestError && reason.status === 409) {
          setOutcome("conflict");
          setMessage("This submission conflicts with a previous use of its retry key. Start a separate request only if that is what you intend.");
        } else if (isUncertain(reason)) {
          setOutcome("unknown");
          setMessage(`${errorText(reason)} Receipt is unconfirmed. Retry the same request to check for acceptance.`);
        } else {
          setOutcome(unresolved ? "unknown" : "ready");
          if (reason instanceof RequestError && reason.retryAt) setCooldown(reason.retryAt);
          setMessage(reason instanceof RequestError && reason.status === 404 ? "This support form is currently unavailable." : errorText(reason));
        }
      }
    });
  }

  function separate() {
    setAttempt(null);
    setOutcome("ready");
    setMessage("");
  }

  return <main className="fd-public">
    <header className="fd-public-header"><Brand /><Link href="/login">Staff sign-in</Link></header>
    <div className="fd-public-grid"><aside className="fd-public-aside"><span className="fd-empty-icon"><Icon name="inbox" /></span>
      <h2>Contact support</h2><p>Tell the support team what happened. An order number can help them review your request.</p>
      <div className="fd-public-privacy"><Icon name="lock" /><p>This form submits a request. It does not verify your identity or order ownership. Leave out passwords and payment details.</p></div>
    </aside>
    <section className="fd-panel fd-public-form">
      {outcome === "accepted" ? <div className="fd-accepted" role="status">
        <span className="fd-accepted-icon"><Icon name="check" /></span><h1>Request received</h1>
        <p>Your request was recorded for review.</p><button type="button" onClick={separate}>Start another request</button>
      </div> : <>
        <h1>Submit a support request</h1>
        <form className="fd-form" onSubmit={submit} aria-busy={action.busy}>
          {message && <Notice>{message}</Notice>}
          {outcome === "unknown" && changed && <Notice tone="info">Changing the submitted details would create a separate request.</Notice>}
          {(outcome === "unknown" && changed || outcome === "conflict") && <div className="fd-form-actions">
            {outcome === "unknown" && attempt && <button type="button" onClick={() => setFields(attempt.fields)}>Restore original submission</button>}
            <button type="button" onClick={separate}>Start separate request</button>
          </div>}
          <div className="fd-form-pair">
            <label htmlFor="support-name">Name <span>(optional)</span><input id="support-name" autoComplete="name" maxLength={120}
              value={fields.name} onChange={event => setFields({ ...fields, name: event.target.value })} disabled={action.busy} /></label>
            <label htmlFor="support-email">Contact email<input id="support-email" type="email" autoComplete="email" required maxLength={254}
              value={fields.email} onChange={event => setFields({ ...fields, email: event.target.value })} disabled={action.busy} /></label>
          </div>
          <label htmlFor="support-order">Order number <span>(optional)</span></label>
          <input id="support-order" maxLength={48} value={fields.order_number} placeholder="e.g. SIM-1001"
            onChange={event => setFields({ ...fields, order_number: event.target.value })} disabled={action.busy} />
          <label htmlFor="support-subject">Subject</label><input id="support-subject" required maxLength={240}
            value={fields.subject} onChange={event => setFields({ ...fields, subject: event.target.value })} disabled={action.busy} />
          <label htmlFor="support-message">How can we help?</label><textarea id="support-message" rows={6} required maxLength={2800}
            aria-describedby="support-size" value={fields.message} onChange={event => setFields({ ...fields, message: event.target.value })} disabled={action.busy} />
          <div className="fd-form-actions"><small id="support-size" role="status">{size > 4096 ? "Request exceeds 4 KiB. Shorten your message." :
            `${fields.message.length} / 2800 characters`}</small>
            <button type="submit" className="fd-primary" disabled={action.busy || !canSend || !!cooldown || size > 4096}>
              {action.busy ? "Submitting…" : outcome === "unknown" ? "Retry same request" : "Submit request"}</button></div>
        </form>
      </>}
    </section></div>
  </main>;
}
