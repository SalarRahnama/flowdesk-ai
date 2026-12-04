import Link from "next/link";
import { StaffWorkspace } from "./staff-workspace";

export default function StaffPage() {
  return (
    <main className="staff-page">
      <header className="brand">
        <span className="mark" aria-hidden="true"><span /><span /><span /></span>
        FlowDesk AI
      </header>
      <StaffWorkspace />
      <Link className="staff-status-link" href="/">Infrastructure status</Link>
    </main>
  );
}
