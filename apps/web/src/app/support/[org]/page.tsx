import { notFound } from "next/navigation";
import { IntakeForm } from "./intake-form";

export const metadata = { title: "FlowDesk AI | Contact support" };

export default async function SupportPage({ params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  if (org.length > 63 || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(org)) notFound();
  return <IntakeForm org={org} />;
}
