import { Suspense } from "react";
import { StaffWorkspace } from "./staff-workspace";

export const metadata = { title: "FlowDesk AI | Staff workspace" };

export default function StaffLayout() {
  return <Suspense fallback={<p className="fd-entry-loading" role="status">Loading staff workspace…</p>}>
    <StaffWorkspace />
  </Suspense>;
}
