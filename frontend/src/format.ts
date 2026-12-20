import type { DocumentStatus, DocumentType, OcrStatus, PageKind, RunStatus } from "./api";

export const DOC_TYPE_LABELS: Record<DocumentType, string> = {
  rhp: "Red Herring Prospectus",
  anchor_letter: "Anchor investor letter",
  investment_policy: "Investment policy",
  price_band_ad: "Price-band advertisement",
  market_snapshot: "Market / NSE snapshot",
  rating_rationale: "Rating rationale",
  cme_exposure: "Capital market exposure",
  template_ipo_working: "Template: IPO Working",
  template_ic_note: "Template: IC Note",
  other: "Other / unclassified",
};

export const STATUS_LABELS: Record<DocumentStatus, string> = {
  registered: "Queued",
  extracting: "Reading…",
  extracted: "Read",
  unsupported: "Registered only",
  failed: "Failed",
};

export const KIND_LABELS: Record<PageKind, string> = {
  native: "Text page",
  scanned: "Scanned page",
  empty: "Blank page",
};

export const OCR_LABELS: Record<OcrStatus, string> = {
  not_needed: "No OCR needed",
  completed: "OCR done",
  unavailable: "OCR not available: needs review",
  failed: "OCR failed: needs review",
};

export const RUN_LABELS: Record<RunStatus, string> = {
  created: "Queued",
  running: "Running",
  interrupted: "Waiting for reviewer",
  completed: "Completed",
  failed: "Failed",
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return "-";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function shortHash(hash: string): string {
  return `${hash.slice(0, 8)}…${hash.slice(-6)}`;
}

/** Position of an evidence box (PDF points) as percentages of the page, for CSS overlays. */
export function bboxToPercent(
  bbox: readonly number[],
  pageWidth: number,
  pageHeight: number,
): { left: string; top: string; width: string; height: string } {
  const [x0 = 0, y0 = 0, x1 = 0, y1 = 0] = bbox;
  const pct = (value: number, total: number) => `${((value / total) * 100).toFixed(3)}%`;
  return {
    left: pct(x0, pageWidth),
    top: pct(y0, pageHeight),
    width: pct(x1 - x0, pageWidth),
    height: pct(y1 - y0, pageHeight),
  };
}

export function isBusy(status: DocumentStatus): boolean {
  return status === "registered" || status === "extracting";
}

// ------------------------------------------------------------------ extracted facts

const UNIT_SUFFIX: Record<string, string> = {
  INR_crore: "crore",
  percent: "%",
  times: "x",
  shares: "shares",
  INR_per_share: "per share",
  count: "",
  days: "days",
  months: "months",
};

/** A fact's value as a person would read it. Exact digits come from the stored decimal text. */
export function formatValue(f: {
  value_decimal: string | null;
  value_text: string | null;
  normalized_unit: string | null;
  validation_status: string;
}): string {
  if (f.validation_status === "placeholder") return "blank in this document";
  if (f.value_decimal !== null) {
    const [whole = "0", fraction] = f.value_decimal.replace(/^(-?)0+(?=\d)/, "$1").split(".");
    const trimmed = fraction?.replace(/0+$/, "") ?? "";
    const negative = whole.startsWith("-");
    const grouped = Number(whole.replace("-", "")).toLocaleString("en-IN");
    const number = `${negative ? "-" : ""}${grouped}${trimmed ? `.${trimmed}` : ""}`;
    const unit = f.normalized_unit ?? "";
    if (unit === "INR_crore") return `₹ ${number} crore`;
    if (unit === "INR_per_share") return `₹ ${number}`;
    if (unit === "percent") return `${number}%`;
    if (unit === "times") return `${number}x`;
    const suffix = UNIT_SUFFIX[unit] ?? unit;
    return suffix ? `${number} ${suffix}` : number;
  }
  return f.value_text ?? "-";
}

export const SEVERITY_ORDER: Record<string, number> = {
  blocking: 0,
  critical: 1,
  conditional: 2,
  informational: 3,
};

export const SEVERITY_LABELS: Record<string, string> = {
  blocking: "Blocking",
  critical: "Critical",
  conditional: "Conditional",
  informational: "For information",
};

export const GROUP_LABELS: Record<string, string> = {
  issuer: "Issuer",
  issue: "The offer",
  capital: "Capital and holdings",
  lockin: "Lock-in",
  governance: "Board of directors",
  risk: "Risk factors",
  business: "Strengths and strategies",
  financial: "Financials (restated)",
  contingent: "Contingent liabilities",
  valuation: "Valuation and peers",
  anchor: "Anchor investors",
  rating: "Credit rating",
  market: "Market data",
  exposure: "Bank exposure",
  policy: "Policy rules (draft)",
};

const METHOD_LABELS: Record<string, string> = {
  native_text: "PDF text layer",
  ocr: "OCR",
  vision_llm: "Vision model (needs review)",
  manual: "Entered by a person",
};

/** How a value was read, for people: a vision-model reading is never shown as plain text. */
export function methodLabel(method: string, confidence: number | null = null): string {
  const label = METHOD_LABELS[method] ?? method.replace(/_/g, " ");
  return confidence !== null ? `${label} · ${(confidence * 100).toFixed(1)}%` : label;
}
