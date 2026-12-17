// Typed client for the AURIS API. Types mirror backend/app/schemas.py.

export type DocumentType =
  | "rhp"
  | "anchor_letter"
  | "investment_policy"
  | "price_band_ad"
  | "market_snapshot"
  | "rating_rationale"
  | "cme_exposure"
  | "template_ipo_working"
  | "template_ic_note"
  | "other";
export type Confidentiality = "public" | "internal" | "confidential" | "restricted";
export type DocumentStatus = "registered" | "extracting" | "extracted" | "unsupported" | "failed";
export type PageKind = "native" | "scanned" | "empty";
export type OcrStatus = "not_needed" | "completed" | "unavailable" | "failed";
export type RunStatus = "created" | "running" | "interrupted" | "completed" | "failed";

export interface DocumentRead {
  id: string;
  filename: string;
  doc_type: DocumentType;
  classification_method: "manual" | "heuristic";
  classification_confidence: number | null;
  classification_reason: string | null;
  content_type: string;
  size_bytes: number;
  sha256: string;
  version_label: string | null;
  document_date: string | null;
  owner: string | null;
  confidentiality: Confidentiality;
  is_synthetic: boolean;
  page_count: number | null;
  status: DocumentStatus;
  status_detail: string | null;
  extractor_version: string | null;
  ingested_at: string;
  extracted_at: string | null;
}

export interface TocEntry {
  level: number;
  title: string;
  start_page: number;
  end_page: number;
}

export interface PageSummary {
  page_number: number;
  page_label: string | null;
  width: number;
  height: number;
  kind: PageKind;
  char_count: number;
  image_coverage: number;
  section_path: string[] | null;
  ocr_status: OcrStatus;
  ocr_engine: string | null;
  redacted_regions: number[][] | null;
}

export interface DocumentDetail extends DocumentRead {
  toc: TocEntry[] | null;
  pages: PageSummary[];
}

export interface EvidenceRead {
  id: string;
  document_id: string;
  document_sha256: string;
  page_number: number;
  bbox: [number, number, number, number];
  text: string;
  method: "native_text" | "ocr" | "vision_llm" | "manual";
  confidence: number | null;
  created_at: string;
}

export interface PageDetail extends PageSummary {
  document_id: string;
  text: string;
  evidence: EvidenceRead[];
}

export interface RunManifest {
  workflow_version: string;
  ingest_version: string;
  ocr_engine: string | null;
  documents: { document_id: string; filename: string; sha256: string; status: string }[];
  issues: string[];
  extraction?: { extraction_version: string; canonical_facts: number } | null;
  review_required?: boolean;
}

export interface RunRead {
  id: string;
  status: RunStatus;
  thread_id: string;
  document_ids: string[];
  manifest: RunManifest | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface Health {
  status: string;
  version: string;
  database: string;
  storage: string;
  ocr_engine: string | null;
}

export interface Stats {
  documents: number;
  documents_by_status: Record<string, number>;
  synthetic_documents: number;
  pages: number;
  scanned_pages: number;
  pages_needing_ocr_review: number;
  evidence: number;
  runs: number;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

function describe(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join("; ");
  }
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message);
  }
  return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(0, "Cannot reach the AURIS server. Is the backend running?", null);
  }
  if (!response.ok) {
    let detail: unknown = null;
    try {
      detail = ((await response.json()) as { detail?: unknown }).detail ?? null;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, describe(detail, `Request failed (${response.status})`), detail);
  }
  return (await response.json()) as T;
}

export interface UploadOptions {
  doc_type?: DocumentType | "";
  version_label?: string;
  document_date?: string;
  owner?: string;
  confidentiality: Confidentiality;
  is_synthetic: boolean;
}

export const api = {
  health: () => request<Health>("/health"),
  stats: () => request<Stats>("/stats"),
  documents: () => request<DocumentRead[]>("/documents"),
  document: (id: string) => request<DocumentDetail>(`/documents/${id}`),
  page: (id: string, page: number) => request<PageDetail>(`/documents/${id}/pages/${page}`),
  reextract: (id: string) => request<DocumentRead>(`/documents/${id}/extract`, { method: "POST" }),
  runs: () => request<RunRead[]>("/runs"),
  createRun: (documentIds: string[]) =>
    request<RunRead>("/runs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ document_ids: documentIds }),
    }),
  upload: (file: File, options: UploadOptions) => {
    const form = new FormData();
    form.append("file", file);
    if (options.doc_type) form.append("doc_type", options.doc_type);
    if (options.version_label) form.append("version_label", options.version_label);
    if (options.document_date) form.append("document_date", options.document_date);
    if (options.owner) form.append("owner", options.owner);
    form.append("confidentiality", options.confidentiality);
    form.append("is_synthetic", String(options.is_synthetic));
    return request<DocumentRead>("/documents", { method: "POST", body: form });
  },
  pageImageUrl: (id: string, page: number, dpi = 110) =>
    `/api/documents/${id}/pages/${page}/image?dpi=${dpi}`,
  evidenceCropUrl: (evidenceId: string) => `/api/evidence/${evidenceId}/crop`,
  originalUrl: (id: string) => `/api/documents/${id}/file`,
  exportUrl: (runId: string, kind: ExportKind) => `/api/runs/${runId}/exports/${EXPORT_FILES[kind]}`,
};

export type ExportKind = "ipo-working" | "ic-note" | "exceptions-compliance" | "audit";
const EXPORT_FILES: Record<ExportKind, string> = {
  "ipo-working": "ipo-working.xlsx",
  "ic-note": "ic-note.docx",
  "exceptions-compliance": "exceptions-compliance.xlsx",
  audit: "audit.zip",
};

// ------------------------------------------------------------------ extracted facts (Decimal values arrive as strings)

export type FieldRole = "candidate" | "canonical";
export type ValidationStatus =
  | "unvalidated"
  | "valid"
  | "invalid"
  | "needs_review"
  | "placeholder"
  | "superseded";
export type Severity = "blocking" | "critical" | "conditional" | "informational";

export interface FieldRow {
  id: string;
  run_id: string;
  document_id: string | null;
  field_key: string;
  role: FieldRole;
  raw_value: string;
  value_text: string | null;
  value_decimal: string | null;
  original_unit: string | null;
  normalized_unit: string | null;
  period: string | null;
  accounting_basis: string | null;
  evidence_id: string | null;
  method: string;
  confidence: number | null;
  validation_status: ValidationStatus;
  entity: string | null;
  extractor: string | null;
  period_start: string | null;
  period_end: string | null;
  period_months: number | null;
  original_value: string | null;
  value_date: string | null;
  page_number: number | null;
  source_priority: number | null;
  selected_candidate_id: string | null;
  details: Record<string, unknown> | null;
}

export interface ExceptionRow {
  id: string;
  run_id: string;
  kind: string;
  severity: Severity;
  status: "open" | "resolved" | "waived";
  field_key: string | null;
  title: string;
  detail: string;
  evidence_ids: string[];
  candidate_ids: string[];
}

export interface FieldSpecInfo {
  key: string;
  label: string;
  group: string;
  kind: string;
  unit: string;
  description: string;
  periodic: string;
  mandatory: boolean;
  if_missing: Severity;
  sources: string[][];
  entity_scoped: boolean;
  multi: boolean;
  section: string;
}

export interface Coverage {
  mandatory_total: number;
  mandatory_found: number;
  missing: { key: string; label: string; severity: Severity }[];
  by_group: { group: string; total: number; found: number }[];
  candidates: number;
  canonical: number;
  needing_review: number;
  open_exceptions: Record<string, number>;
}

export interface FieldDetail {
  field: FieldRow;
  selected: FieldRow | null;
  supporting: FieldRow[];
  competing: FieldRow[];
  evidence: EvidenceRead[];
}

export interface MetricRead {
  id: string;
  metric_key: string;
  status: "computed" | "blocked" | "stale";
  freshness_status: "fresh" | "stale" | null;
  exact_value: string | null;
  value: string | null;
  unit: string | null;
  blocked_reason: string | null;
  validation_issues: { detail?: string | null }[];
  warnings: string[];
  formula: string;
  revision: number | null;
}

export const factsApi = {
  metrics: (id: string) => request<MetricRead[]>(`/runs/${id}/metrics`),
  calculate: (id: string) => request<MetricRead[]>(`/runs/${id}/calculations`, { method: "POST" }),
  catalog: () => request<FieldSpecInfo[]>("/catalog/fields"),
  run: (id: string) => request<RunRead>(`/runs/${id}`),
  fields: (runId: string) => request<FieldRow[]>(`/runs/${runId}/fields?role=canonical&limit=5000`),
  exceptions: (runId: string) => request<ExceptionRow[]>(`/runs/${runId}/exceptions`),
  coverage: (runId: string) => request<Coverage>(`/runs/${runId}/coverage`),
  fieldDetail: (fieldId: string) => request<FieldDetail>(`/fields/${fieldId}`),
  evidence: (evidenceId: string) => request<EvidenceRead>(`/evidence/${evidenceId}`),
};
