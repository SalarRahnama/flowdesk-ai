import Link from "next/link";
import { ServiceStatus } from "./service-status";

export default function Home() {
  return (
    <main>
      <header className="brand">
        <span className="mark" aria-hidden="true">
          <span />
          <span />
          <span />
        </span>
        FlowDesk AI
      </header>
      <section className="heading">
        <p className="stage">CP01 · Development environment</p>
        <h1>Infrastructure status</h1>
        <p>Live checks for the API, PostgreSQL, and Redis.</p>
      </section>
      <ServiceStatus />
      <Link className="staff-status-link" href="/staff">Staff sign-in</Link>
    </main>
  );
}
