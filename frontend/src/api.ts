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
  review_stage?: "submitted" | "rejected" | "approved" | "released" | "changed" | null;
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

// Only an explicit sample request bypasses sessions. Old snapshot=auto links must retry live access.
export const hasSnapshot = import.meta.env.MODE === "demo";
export const demo = hasSnapshot && new URLSearchParams(window.location.search).get("snapshot") === "1";

function demoPath(path: string) {
  const [route, query] = path.split("?");
  const node = query?.startsWith("node=") ? "/" + query.slice(5).replace(/[^a-zA-Z0-9_-]/g, "_") : "";
  return `/demo${route}${node}.json`;
}

// Several parts of a page often ask for the same thing at once. While one such read is on its
// way they share it, and any write clears the list so nobody is handed an answer from before it.
const inFlight = new Map<string, Promise<unknown>>();

function request<T>(path: string, init?: RequestInit): Promise<T> {
  const write = !!init?.method && init.method !== "GET";
  if (write) {
    inFlight.clear();
    return send<T>(path, init).finally(() => inFlight.clear());
  }
  const shared = inFlight.get(path);
  if (shared) return shared as Promise<T>;
  const pending = send<T>(path, init).finally(() => {
    if (inFlight.get(path) === pending) inFlight.delete(path);
  });
  inFlight.set(path, pending);
  return pending;
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  if (demo && init?.method && init.method !== "GET") {
    throw new ApiError(405, "The public demo is read-only.", null);
  }
  let response: Response;
  try {
    response = await fetch(demo ? demoPath(path) : `/api${path}`, init?.method && init.method !== "GET"
      ? { ...init, headers: { ...init.headers, "X-Auris-Request": "1" } }
      : init);
  } catch {
    if (demo) throw new ApiError(0, "Could not load the synthetic example. Check your connection.", null);
    throw new ApiError(0, "Cannot reach the AURIS server. Is the backend running?", null);
  }
  if (!response.ok) {
    if (response.status === 401 && !demo && !path.startsWith("/session")) {
      window.dispatchEvent(new Event("auris:expired"));
    }
    let detail: unknown = null;
    try {
      detail = ((await response.json()) as { detail?: unknown }).detail ?? null;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, describe(detail, `Request failed (${response.status})`), detail);
  }
  if (response.status === 204) return undefined as T;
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
    demo ? `/demo/documents/${id}/pages/${page}.png` : `/api/documents/${id}/pages/${page}/image?dpi=${dpi}`,
  evidenceCropUrl: (id: string) => demo ? `/demo/evidence/${id}.png` : `/api/evidence/${id}/crop`,
  originalUrl: (id: string, filename: string) =>
    demo ? `/demo/originals/${encodeURIComponent(filename)}` : `/api/documents/${id}/file`,
  exportUrl: (runId: string, kind: ExportKind) =>
    demo ? `/examples/${EXPORT_FILES[kind]}` : `/api/runs/${runId}/exports/${EXPORT_FILES[kind]}`,
};

export type ExportKind = "ipo-working" | "ic-note" | "ic-note-pdf" | "exceptions-compliance" | "audit";
const EXPORT_FILES: Record<ExportKind, string> = {
  "ipo-working": "ipo-working.xlsx",
  "ic-note": "ic-note.docx",
  "ic-note-pdf": "ic-note.pdf",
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
  validation_issues: {
    detail?: string | null;
    reason?: string | null;
    field_key?: string | null;
    expected_value?: string | null;
  }[];
  warnings: string[];
  formula: string;
  revision: number | null;
}

export interface WhatIfFigure { value: string | null; status: string; blocking_reasons: string[] }
export interface WhatIfRead {
  price: string | null;
  floor: string | null;
  cap: string | null;
  pe: WhatIfFigure | null;
  market_cap: WhatIfFigure | null;
  mcap_min: string | null;
  blocked: string | null;
  saved: boolean;
}

export interface CompareSide {
  value: string;
  unit: string | null;
  document_id: string | null;
  filename: string | null;
  page: number | null;
  evidence_id: string | null;
}
export interface CompareFact {
  field_key: string;
  label: string;
  entity: string | null;
  period: string | null;
  before: CompareSide | null;
  after: CompareSide | null;
}
export interface CompareRead {
  changed: CompareFact[];
  added: CompareFact[];
  removed: CompareFact[];
  unchanged: number;
  metrics: { metric_key: string; unit: string | null; before: string | null; after: string | null }[];
}

export interface RedFlagInput {
  field_key: string;
  label: string;
  period: string;
  statement: string;
  value: string;
  unit: string;
  needs_review: boolean;
  document_id: string | null;
  filename: string | null;
  page: number | null;
  evidence_id: string | null;
}

export interface RedFlag {
  key: string;
  topic: string;
  title: string;
  rule: string;
  status: "flag" | "clear" | "not_checked";
  severity: "high" | "watch" | null;
  findings: string[];
  question: string | null;
  reason: string | null;
  inputs: RedFlagInput[];
}

export interface TieResult {
  period: string;
  period_name: string;
  ok: boolean;
  printed: string;
  worked: string;
  difference: string;
  inputs: RedFlagInput[];
}

export interface SumCheck {
  key: string;
  title: string;
  results: TieResult[];
}

export const factsApi = {
  selfCheck: (id: string) => request<SumCheck[]>(`/runs/${id}/self-check`),
  redFlags: (id: string) => request<RedFlag[]>(`/runs/${id}/red-flags`),
  compare: (id: string, base?: string) =>
    request<CompareRead>(`/runs/${id}/compare${base ? `?base=${encodeURIComponent(base)}` : ""}`),
  metrics: (id: string) => request<MetricRead[]>(`/runs/${id}/metrics`),
  whatIf: (id: string, price?: string) =>
    request<WhatIfRead>(`/runs/${id}/what-if${price ? `?price=${encodeURIComponent(price)}` : ""}`),
  calculate: (id: string) => request<MetricRead[]>(`/runs/${id}/calculations`, { method: "POST" }),
  catalog: () => request<FieldSpecInfo[]>("/catalog/fields"),
  run: (id: string) => request<RunRead>(`/runs/${id}`),
  fields: (runId: string) => request<FieldRow[]>(`/runs/${runId}/fields?role=canonical&limit=5000`),
  field: (runId: string, key: string) =>
    request<FieldRow[]>(`/runs/${runId}/fields?role=canonical&key=${encodeURIComponent(key)}&limit=1`),
  exceptions: (runId: string) => request<ExceptionRow[]>(`/runs/${runId}/exceptions`),
  coverage: (runId: string) => request<Coverage>(`/runs/${runId}/coverage`),
  fieldDetail: (fieldId: string) => request<FieldDetail>(`/fields/${fieldId}`),
  evidence: (evidenceId: string) => request<EvidenceRead>(`/evidence/${evidenceId}`),
};

// ------------------------------------------------------------------ human review (backend/app/api/review.py)

export type ExceptionStatus = "open" | "resolved" | "waived";
export type GateCategory =
  | "missing_evidence"
  | "material_conflict"
  | "stale_data"
  | "uncertain_policy"
  | "blocking_exception";
export type PolicyOutcome = "pass" | "fail" | "conditional" | "manual_review";

export interface ReviewEventRow {
  id: string;
  run_id: string | null;
  exception_id: string | null;
  actor: string;
  action: string;
  target_type: string;
  target_id: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  rationale: string;
  created_at: string;
}

export interface QueueException extends ExceptionRow {
  details: Record<string, unknown> | null;
  created_at: string;
  resolved_at: string | null;
}

export interface GateItem {
  category: GateCategory;
  exception_id: string | null;
  kind: string;
  severity: Severity;
  field_key: string | null;
  rule_id: string | null;
  title: string;
}

export interface QueueItem {
  exception: QueueException;
  gate: GateCategory | null;
  current_field_id: string | null;
  events: ReviewEventRow[];
}

export interface ReviewQueue {
  run_id: string;
  run_status: RunStatus;
  gates: GateItem[];
  counts: { status: Record<string, number>; severity: Record<string, number>; gate: Record<string, number> };
  items: QueueItem[];
}

export interface PolicyTestRow {
  id: string;
  rule_id: string;
  rule_version: string;
  clause: string;
  operator: string;
  threshold: string;
  actual_value: string | null;
  outcome: PolicyOutcome;
  explanation: string;
  evaluated_at: string;
  source: "engine" | "reviewer";
  actor: string | null;
  freshness_status: "fresh" | "stale";
}

export interface Comparison {
  exception: QueueException;
  current: FieldRow[];
  history: FieldRow[];
  candidates: FieldRow[];
  evidence: EvidenceRead[];
  events: ReviewEventRow[];
  policy_test: PolicyTestRow | null;
}

export interface Propagation {
  id: string;
  trigger_event_id: string | null;
  changed_fields: string[];
  effects: {
    reason?: string;
    metrics?: { affected: string[]; changed: string[] };
    policies?: { affected: string[]; changed: string[] };
    sections?: { affected: string[]; changed: string[] };
    sign_offs_invalidated?: string[];
  };
  created_at: string;
}

export interface DecisionResult {
  event: ReviewEventRow;
  field: FieldRow | null;
  verification: { status: string; issues: string[] } | null;
  exception: QueueException | null;
  propagation: Propagation | null;
}

export interface FactDecisionBody {
  actor: string;
  rationale: string;
  action: "correct" | "confirm";
  field_id?: string | null;
  field_key?: string | null;
  value?: string | null;
  unit?: string | null;
  candidate_id?: string | null;
  evidence_id?: string | null;
  period?: string | null;
  entity?: string | null;
  exception_id?: string | null;
}

export interface SignOffRow {
  id: string;
  stage: "maker" | "checker" | "release";
  status: "active" | "rejected" | "invalidated" | "superseded";
  actor: string;
  rationale: string;
  content_hash: string;
  created_at: string;
  closed_at: string | null;
  closed_reason: string | null;
}

export interface PolicySummary {
  rule_id: string;
  criterion: string;
  outcome: PolicyOutcome | "not_evaluated";
  source: string | null;
  actor: string | null;
  pending: boolean;
  failed: boolean;
}

export interface SignOffStatus {
  decision_version: string;
  run_id: string;
  content_hash: string;
  maker: SignOffRow | null;
  checker: SignOffRow | null;
  release: SignOffRow | null;
  history: SignOffRow[];
  submit_blockers: string[];
  release_blockers: string[];
  can_submit: boolean;
  can_release: boolean;
  approval_valid: boolean;
  authorized_approvers_configured: boolean;
  policies: PolicySummary[];
  pending_policies: string[];
  failed_policies: string[];
}

export interface LineageNode {
  id: string;
  type: "source" | "field" | "formula" | "metric" | "policy" | "section";
  label: string;
  [key: string]: unknown;
}

export interface Lineage {
  run_id: string;
  focus: string | null;
  nodes: LineageNode[];
  edges: { from: string; to: string; relation: string }[];
}

export interface Checkpoint {
  thread_id: string;
  checkpoint_id: string | null;
  next: string[];
  checkpoints: number;
  review_rounds: number;
  durable: boolean;
}

export type NarrativeStatus = "draft" | "accepted" | "rejected" | "stale" | "superseded";

export interface NarrativeParagraph {
  text: string;
  citations: string[];
  risk_flag?: boolean;
}

export interface NarrativeSource {
  type: "field" | "metric";
  key: string;
  citation?: string;
  document?: string;
  page?: number | null;
  /** For a calculation: the pages its inputs come from. */
  documents?: { document: string; page: number | null }[];
}

export interface NarrativeSectionRow {
  id: string;
  section_key: string;
  revision: number;
  status: NarrativeStatus;
  provider: string;
  model: string | null;
  prompt_version: string;
  paragraphs: NarrativeParagraph[];
  rejected: { kind: string; text: string; reasons: string[] }[];
  sources: Record<string, NarrativeSource>;
  requested_by: string;
  reviewed_by: string | null;
  review_rationale: string | null;
  reviewed_at: string | null;
  stale_reason: string | null;
  created_at: string;
}

export interface NarrativeState {
  enabled: boolean;
  provider: string | null;
  reason: string | null;
  label: string;
  headings: Record<string, string>;
  sections: NarrativeSectionRow[];
}

function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

type Who = { actor: string; rationale: string };
type SignOffDecision = Who & { expected_version: string };

export const reviewApi = {
  events: (id: string) => request<ReviewEventRow[]>(`/runs/${id}/review/events`),
  searchEvidence: (runId: string, query: string) =>
    request<EvidenceRead[]>(`/runs/${runId}/review/evidence?q=${encodeURIComponent(query)}`),
  queue: (runId: string) => request<ReviewQueue>(`/runs/${runId}/review/queue`),
  compare: (runId: string, exceptionId: string) =>
    request<Comparison>(`/runs/${runId}/review/exceptions/${exceptionId}`),
  decideFact: (runId: string, body: FactDecisionBody) => post<DecisionResult>(`/runs/${runId}/review/facts`, body),
  waive: (runId: string, exceptionId: string, who: Who) =>
    post<DecisionResult>(`/runs/${runId}/review/exceptions/${exceptionId}/waive`, who),
  comment: (runId: string, exceptionId: string, who: Who) =>
    post<DecisionResult>(`/runs/${runId}/review/exceptions/${exceptionId}/comment`, who),
  determine: (runId: string, ruleId: string, body: Who & { outcome: PolicyOutcome }) =>
    post<DecisionResult>(`/runs/${runId}/review/policies/${ruleId}`, body),
  propagations: (runId: string) => request<Propagation[]>(`/runs/${runId}/review/propagations`),
  resume: (runId: string, actor: string, note: string) => post<RunRead>(`/runs/${runId}/resume`, { actor, note }),
  checkpoint: (runId: string) => request<Checkpoint>(`/runs/${runId}/checkpoint`),
  signoff: (runId: string) => request<SignOffStatus>(`/runs/${runId}/signoff`),
  submit: (runId: string, who: SignOffDecision) => post<SignOffStatus>(`/runs/${runId}/signoff/submit`, who),
  approve: (runId: string, who: SignOffDecision) => post<SignOffStatus>(`/runs/${runId}/signoff/approve`, who),
  reject: (runId: string, who: SignOffDecision) => post<SignOffStatus>(`/runs/${runId}/signoff/reject`, who),
  release: (runId: string, who: SignOffDecision) => post<SignOffRow>(`/runs/${runId}/release`, who),
  lineage: (runId: string, node?: string) =>
    request<Lineage>(`/runs/${runId}/lineage${node ? `?node=${encodeURIComponent(node)}` : ""}`),
  releaseUrl: (runId: string) => `/api/runs/${runId}/exports/release.zip`,
  narrative: (runId: string) => request<NarrativeState>(`/runs/${runId}/narrative`),
  generateNarrative: (runId: string, actor: string) => post<NarrativeState>(`/runs/${runId}/narrative`, { actor }),
  acceptNarrative: (runId: string, section: string, who: Who & { section_id: string }) =>
    post<NarrativeState>(`/runs/${runId}/narrative/${section}/accept`, who),
  rejectNarrative: (runId: string, section: string, who: Who & { section_id: string }) =>
    post<NarrativeState>(`/runs/${runId}/narrative/${section}/reject`, who),
};

export interface Identity {
  version: string;
  actor: string;
  role: "analyst" | "reviewer";
  evaluation: boolean;
  guest: boolean;
  expires: number;
}

export interface Access {
  user: Identity | null;
  guest_access: boolean;
  staff_login: boolean;
}

export const sessions = {
  current: () => request<Access>("/session"),
  version: () => request<{version: string}>("/session/version"),
  start: (role: Identity["role"]) => post<Identity>("/session/guest", { role }),
  login: (account: string, password: string) => post<Identity>("/session/login", { account, password }),
  logout: () => post<void>("/session/logout", {}),
};
