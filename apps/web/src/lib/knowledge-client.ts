import { isUncertain, orgPath, record, RequestError, type Schema } from "./support-client";

export const OFFLINE = "offline-sha256-unit-v1";
export const SEMANTIC = "e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3";
export const SCOPES = ["general", "shipping", "returns"] as const;
export const UUID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
export const LOCALE = /^[a-z]{2}(?:-[A-Z]{2})?$/;
export const FILE_LIMIT = 10 * 1024 * 1024;
export const files = { txt: "text/plain", md: "text/markdown", pdf: "application/pdf" } as const;
export const knowledgeApi = (org: string) => `${orgPath(org)}/knowledge`;
export const knowledgeUrl = (org: string) => `/staff/${encodeURIComponent(org)}/knowledge`;
export const evidenceChannel = (org: string) => `flowdesk-evidence:${org}`;

export function notifyEvidenceChange(org: string) {
  if (typeof BroadcastChannel !== "function") return;
  const channel = new BroadcastChannel(evidenceChannel(org));
  channel.postMessage("changed");
  channel.close();
}
export const profileName = (profile: string) => profile === OFFLINE ? "Deterministic qualification" :
  profile === SEMANTIC ? "Multilingual E5-small" : "Unrecognized profile";

export function validProfile(value: unknown) {
  return record(value) && typeof value.active_profile === "string" && typeof value.semantic_profile === "string" &&
    typeof value.semantic_available === "boolean" && typeof value.semantic_qualified === "boolean";
}

export function validUpload(value: unknown) {
  return record(value) && [value.document_id, value.version_id, value.job_id].every(id => typeof id === "string" && UUID.test(id));
}

export function validJob(value: unknown) {
  return record(value) && [value.id, value.document_id, value.version_id].every(id => typeof id === "string" && UUID.test(id)) &&
    ["pending", "leased", "complete", "dead"].includes(String(value.state)) &&
    ["queued", "processing", "retry", "finished"].includes(String(value.phase)) &&
    typeof value.attempts === "number" && typeof value.max_attempts === "number";
}

export function validCitation(value: unknown) {
  return record(value) && [value.document_id, value.version_id, value.evidence_id].every(id => typeof id === "string" && UUID.test(id)) &&
    typeof value.excerpt === "string" && typeof value.title === "string" && typeof value.profile === "string" &&
    typeof value.checksum === "string" && /^[a-f0-9]{64}$/.test(value.checksum) &&
    typeof value.source_start === "number" && typeof value.source_end === "number";
}

export function validRetrieval(value: unknown) {
  return record(value) && ["evidence", "no_eligible_policy", "insufficient_relevance", "budget_exhausted", "conflict"].includes(String(value.status)) &&
    typeof value.profile === "string" && Array.isArray(value.citations) && value.citations.length <= 8 &&
    value.count === value.citations.length && value.citations.every(item => validCitation(item) && item.profile === value.profile) &&
    typeof value.budget_used === "number" && typeof value.budget_limit === "number";
}

export function uploadMetadata(metadata: object) {
  return btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(metadata))))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function effectiveLabel(from: string, until: string | null) {
  return `${when(from)} → ${until ? when(until) : "No end date"}`;
}

export function when(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export function sourceLabel(source: { source_page: number | null; source_heading: string | null }) {
  return source.source_page !== null ? `Page ${source.source_page}` : source.source_heading || "Normalized text";
}

const failures: Record<string, string> = {
  embedding_unavailable: "Semantic search is unavailable. Try again when the local provider is available.",
  embedding_input_limit: "This version exceeds the indexing capacity of 128 source chunks or 512 embedding units.",
  knowledge_storage_unavailable: "Document storage is temporarily unavailable.",
  storage_unavailable: "Document storage was unavailable.",
  source_integrity: "The source failed an integrity check.",
  source_missing: "The stored source could not be located.",
  invalid_utf8: "The source was not valid UTF-8.",
  invalid_text: "The source contains unsupported text.",
  empty_source: "The parser found no usable text.",
  invalid_query: "The query exceeds the model input limit or contains unsupported text. Shorten it and try again.",
  incompatible_profile: "The version is incompatible with the required embedding profile.",
  profile_unqualified: "The server has no current qualification evidence for the semantic profile.",
  profile_changed: "The active profile changed. Refresh and search again.",
  index_not_ready: "The compatible index is not ready for this policy scope and locale.",
  pdf_malformed: "The PDF parser could not read this source.",
  pdf_encrypted: "The PDF is encrypted. Upload an unencrypted source as a new version.",
  pdf_active_content: "The parser rejected active PDF content.",
  pdf_unsupported: "The parser does not support this PDF.",
  parser_output_limit: "The parsed output exceeded the processing limit.",
  parser_resource_limit: "The parser reached its resource limit.",
  parser_timeout: "The parser exceeded its time limit.",
  parser_unavailable: "The parser was unavailable.",
  document_withdrawn: "The owning document has been withdrawn.",
  deadline: "The job reached its processing deadline.",
  interrupted: "Processing stopped before completion.",
};

export function failureText(code?: string | null) {
  return code ? failures[code] ?? `Processing classification: ${code.replaceAll("_", " ")}.` : "No failure classification reported.";
}

export function knowledgeError(reason: unknown, fallback: string) {
  if (!(reason instanceof RequestError)) return fallback;
  if (failures[reason.code]) return failures[reason.code];
  if (reason.status === 401) return "Your session expired. Sign in again.";
  if (reason.status === 403) return "Your current permissions do not allow this action.";
  if (reason.status === 404) return "This resource is unavailable in your current organization.";
  if (reason.status === 413) return "The request exceeds the supported size limit.";
  if (reason.status === 415) return "The file format or source encoding is unsupported.";
  if (reason.status === 422) return "Check the file, metadata or search values and try again.";
  if (reason.status === 429) return reason.retryAt ? `Too many requests. Try again after ${when(new Date(reason.retryAt).toISOString())}.` :
    "Too many requests. Wait before trying again.";
  return fallback;
}

export const uncertain = isUncertain;
export type Citation = Schema<"Citation">;
