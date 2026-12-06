"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { knowledgeApi, knowledgeUrl, UUID } from "../../lib/knowledge-client";
import { KnowledgeDocument, KnowledgeLibrary } from "./knowledge-management";
import { KnowledgeProfile, KnowledgeRetrieval } from "./knowledge-search";
import { Empty, useScope } from "./support-ui";

type View = { kind: "library" | "retrieval" | "profile"; key: string } |
  { kind: "document" | "version"; key: string; documentId: string; versionId?: string };

export function knowledgeRoute(parts: string[]): View | null {
  if (!parts.length) return { kind: "library", key: "library" };
  if (parts.length === 1 && (parts[0] === "retrieval" || parts[0] === "profile")) return { kind: parts[0], key: parts[0] };
  if (parts[0] !== "documents" || !UUID.test(parts[1] ?? "")) return null;
  if (parts.length === 2) return { kind: "document", key: parts.join("/"), documentId: parts[1] };
  if (parts.length === 4 && parts[2] === "versions" && UUID.test(parts[3])) {
    return { kind: "version", key: parts.join("/"), documentId: parts[1], versionId: parts[3] };
  }
  return null;
}

export function KnowledgeWorkspace({ view }: { view: View }) {
  const { org, refreshScope } = useScope();
  const [denied, setDenied] = useState(false);
  const admin = org.role === "administrator";
  const url = knowledgeUrl(org.slug);
  const api = knowledgeApi(org.slug);
  const revoke = useCallback(() => { setDenied(true); refreshScope(); }, [refreshScope]);
  if (denied || (view.kind !== "retrieval" && !admin)) return <section className="fd-panel kn-workspace">
    <Empty title="Knowledge access unavailable">Your current membership does not allow this view.</Empty>
  </section>;
  const library = view.kind === "library" || view.kind === "document" || view.kind === "version";
  return <section className="kn-workspace">
    <nav className="kn-tabs" aria-label="Knowledge workspace">
      {admin && <Link href={url} aria-current={library ? "page" : undefined}>Documents</Link>}
      <Link href={`${url}/retrieval`} aria-current={view.kind === "retrieval" ? "page" : undefined}>Policy retrieval</Link>
      {admin && <Link href={`${url}/profile`} aria-current={view.kind === "profile" ? "page" : undefined}>Embedding profiles</Link>}
    </nav>
    {view.kind === "library" && <KnowledgeLibrary api={api} url={url} denied={revoke} />}
    {(view.kind === "document" || view.kind === "version") && <KnowledgeDocument api={api} url={url}
      documentId={view.documentId} versionId={view.versionId} denied={revoke} />}
    {view.kind === "retrieval" && <KnowledgeRetrieval api={api} denied={revoke} />}
    {view.kind === "profile" && <KnowledgeProfile api={api} url={url} denied={revoke} />}
  </section>;
}
