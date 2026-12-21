import "./workbench/reading.css";
import type { ReactNode } from "react";
import {
  DOC_TYPE_LABELS,
  KIND_LABELS,
  OCR_LABELS,
  RUN_LABELS,
  STATUS_LABELS,
} from "./format";
import type { DocumentRead, OcrStatus, PageKind, RunStatus } from "./api";
import LoaderSheet from "./workbench/LoaderSheet";

type Tone = "neutral" | "good" | "warn" | "bad" | "info";

/** A small (i) that explains a label on hover or focus, so the page itself stays quiet. */
export function Info({ text }: { text: string }) {
  return (
    <span className="info-tip" tabIndex={0} role="note" aria-label={text} data-tip={text}>
      i
    </span>
  );
}

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function StatusBadge({ status }: { status: DocumentRead["status"] }) {
  const tone: Tone =
    status === "extracted"
      ? "good"
      : status === "failed"
        ? "bad"
        : status === "unsupported"
          ? "neutral"
          : "info";
  return <Badge tone={tone}>{STATUS_LABELS[status]}</Badge>;
}

export function RunBadge({ status }: { status: RunStatus }) {
  const tone: Tone =
    status === "completed" ? "good" : status === "failed" ? "bad" : status === "interrupted" ? "warn" : "info";
  return <Badge tone={tone}>{RUN_LABELS[status]}</Badge>;
}

export function KindBadge({ kind }: { kind: PageKind }) {
  return <Badge tone={kind === "scanned" ? "info" : "neutral"}>{KIND_LABELS[kind]}</Badge>;
}

export function OcrBadge({ status }: { status: OcrStatus }) {
  const tone: Tone =
    status === "completed" ? "good" : status === "not_needed" ? "neutral" : "warn";
  return <Badge tone={tone}>{OCR_LABELS[status]}</Badge>;
}

export function SyntheticBadge() {
  return (
    <Badge tone="warn">
      <span title="Test data created for the software. Not a real Tonbo document.">SYNTHETIC</span>
    </Badge>
  );
}

export function DocTypeLabel({ doc }: { doc: DocumentRead }) {
  return (
    <span>
      {DOC_TYPE_LABELS[doc.doc_type]}
      {doc.classification_method === "heuristic" && (
        <span
          className="muted small"
          title={`Suggested automatically (${doc.classification_reason ?? "no reason recorded"}). Not verified.`}
        >
          {" "}
          · suggested
        </span>
      )}
    </span>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="note note-bad" role="alert">
      <span>{message}</span>
      {onRetry && (
        <button className="btn btn-small" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return (
    <div className="loading-block" role="status">
      <LoaderSheet />
      <p>Loading {what}…</p>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children && <p className="muted">{children}</p>}
    </div>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        <h1 data-long={title.length > 34 ? "" : undefined}>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}
