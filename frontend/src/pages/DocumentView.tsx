import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowUpRight, Copy } from "lucide-react";
import FeedbackButton from "../FeedbackButton";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, type EvidenceRead } from "../api";
import {
  DocTypeLabel,
  ErrorNote,
  KindBadge,
  Loading,
  OcrBadge,
  PageHeader,
  StatusBadge,
  SyntheticBadge,
} from "../components";
import { bboxToPercent, formatBytes, formatDateTime, isBusy, methodLabel } from "../format";
import { useLoad } from "../hooks";
import PageWindow from "../workbench/PageWindow";

function EvidencePanel({
  evidence,
  slide,
  onClose,
}: {
  evidence: EvidenceRead;
  slide: boolean;
  onClose: () => void;
}) {
  const [result, setResult] = useState<"ready" | "pending" | "success" | "error">("ready");
  useEffect(() => {
    if (result !== "success" && result !== "error") return;
    const timer = window.setTimeout(() => setResult("ready"), 1750);
    return () => window.clearTimeout(timer);
  }, [result]);

  async function copy() {
    if (result === "pending") return;
    setResult("pending");
    try {
      await navigator.clipboard.writeText(evidence.id);
      setResult("success");
    } catch {
      setResult("error");
    }
  }
  return (
    <aside className="card evidence-panel" aria-label="Selected evidence">
      <div className="row-between">
        <h3>Source</h3>
        <button className="btn btn-small btn-ghost" onClick={onClose} aria-label="Close">
          Close
        </button>
      </div>
      <p className="evidence-text">{evidence.text}</p>
      {!slide && (
        <div className="evidence-crop">
          <PageWindow evidence={evidence} />
        </div>
      )}
      <p className="evidence-where">
        {slide ? "Slide" : "Page"} {evidence.page_number} · {methodLabel(evidence.method, evidence.confidence)}
      </p>
      <details className="evidence-tech">
        <summary>Technical details</summary>
        <dl className="meta">
          <dt>Evidence ID</dt>
          <dd>
            <code>{evidence.id}</code>{" "}
            <FeedbackButton
              type="button"
              className="btn-small"
              icon={Copy}
              state={result}
              label="Copy"
              pending="Copying…"
              success="Copied"
              failure="Copy failed"
              onClick={copy}
            />
          </dd>
          <dt>Position (pt)</dt>
          <dd>{evidence.bbox.map((v) => v.toFixed(1)).join(", ")}</dd>
          <dt>Document hash</dt>
          <dd>
            <code title={evidence.document_sha256}>{evidence.document_sha256.slice(0, 16)}…</code>
          </dd>
        </dl>
      </details>
    </aside>
  );
}

function PageViewer({
  documentId,
  pageNumber,
  slide,
}: {
  documentId: string;
  pageNumber: number;
  slide: boolean;
}) {
  const page = useLoad(() => api.page(documentId, pageNumber), [documentId, pageNumber]);
  const [params, setParams] = useSearchParams();
  const selectedId = params.get("evidence");
  const [previewId, setPreviewId] = useState<string | null>(null);
  function setSelectedId(id: string | null) {
    if (id === selectedId) return;
    const next = new URLSearchParams(params);
    if (id) next.set("evidence", id);
    else next.delete("evidence");
    setParams(next, { preventScrollReset: true });
  }
  const sourceButtons = useRef(new Map<string, HTMLButtonElement>());
  const details = useRef<HTMLDivElement>(null);
  const [showRedactions, setShowRedactions] = useState(true);
  const [imageFailed, setImageFailed] = useState(false);

  const selected = useMemo(
    () => page.data?.evidence.find((e) => e.id === selectedId) ?? null,
    [page.data, selectedId],
  );

  useEffect(() => {
    if (selected) details.current?.focus({ preventScroll: false });
  }, [selected]);

  if (page.error) return <ErrorNote message={page.error} onRetry={page.reload} />;
  if (!page.data) return <Loading what={`page ${pageNumber}`} />;
  const p = page.data;

  return (
    <div className="viewer">
      <div className="viewer-main">
        <div className="viewer-tools">
          <KindBadge kind={p.kind} /> <OcrBadge status={p.ocr_status} />
          {p.ocr_engine && <span className="small muted">{p.ocr_engine}</span>}
          {p.redacted_regions && p.redacted_regions.length > 0 && (
            <label className="check small">
              <input
                type="checkbox"
                checked={showRedactions}
                onChange={(e) => setShowRedactions(e.target.checked)}
              />
              Mark {p.redacted_regions.length} redacted area(s)
            </label>
          )}
        </div>
        {p.ocr_status === "unavailable" || p.ocr_status === "failed" ? (
          <div className="note note-warn" role="status">
            This scanned page has not been read, so its values are <strong>unknown</strong> and will be
            flagged for review rather than guessed.
          </div>
        ) : null}
        {slide ? (
          <div className="card">
            <h3>Extracted slide text</h3>
            <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{p.text}</p>
          </div>
        ) : (
          <div className="page-frame" style={{ aspectRatio: `${p.width} / ${p.height}` }}>
            {imageFailed ? (
              <p className="muted pad">The page image could not be loaded.</p>
            ) : (
              <img
                src={api.pageImageUrl(documentId, pageNumber, 130)}
                alt={`Page ${pageNumber} of the document`}
                onError={() => setImageFailed(true)}
              />
            )}
            {/* Exact PDF coordinates are a pointer shortcut to the full-size controls alongside. */}
            {p.evidence.map((e) => (
              <span
                key={e.id}
                aria-hidden="true"
                className={`box ${e.method === "ocr" ? "box-ocr" : ""} ${e.method === "vision_llm" ? "box-vision" : ""} ${e.id === selectedId ? "box-active" : ""} ${e.id === previewId ? "box-preview" : ""}`}
                style={bboxToPercent(e.bbox, p.width, p.height)}
                onClick={() => setSelectedId(e.id)}
                title={e.text.slice(0, 120)}
              />
            ))}
            {showRedactions &&
              p.redacted_regions?.map((r, i) => (
                <div
                  key={i}
                  className="box box-redacted"
                  style={bboxToPercent(r, p.width, p.height)}
                  aria-hidden
                />
              ))}
          </div>
        )}
      </div>
      <div className="viewer-side">
        {selected && (
          <div ref={details} tabIndex={-1} className="selected-source">
            <EvidencePanel
              key={selected.id}
              slide={slide}
              evidence={selected}
              onClose={() => {
                setSelectedId(null);
                sourceButtons.current.get(selected.id)?.focus();
              }}
            />
          </div>
        )}
        <div className="card">
          <h3>Evidence on this page ({p.evidence.length})</h3>
          <p className="small muted">
            {slide
              ? "Select a line to inspect its source."
              : "Click a box on the page, or a line below, to see its source."}
          </p>
          <ol className="evidence-list">
            {p.evidence.map((e) => (
              <li key={e.id}>
                <button
                  className="link"
                  ref={(node) => {
                    if (node) sourceButtons.current.set(e.id, node);
                    else sourceButtons.current.delete(e.id);
                  }}
                  onPointerEnter={() => setPreviewId(e.id)}
                  onPointerLeave={() => setPreviewId(null)}
                  onFocus={() => setPreviewId(e.id)}
                  onBlur={() => setPreviewId(null)}
                  aria-pressed={selectedId === e.id}
                  onClick={() => setSelectedId(e.id)}
                >
                  {e.text.length > 90 ? `${e.text.slice(0, 90)}…` : e.text}
                </button>
              </li>
            ))}
          </ol>
          {p.evidence.length === 0 && <p className="muted">No readable text on this page.</p>}
        </div>
      </div>
    </div>
  );
}

export default function DocumentView() {
  const { documentId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const doc = useLoad(
    () => api.document(documentId),
    [documentId],
    (d) => isBusy(d.status),
  );

  if (doc.error) return <ErrorNote message={doc.error} onRetry={doc.reload} />;
  if (!doc.data || doc.data.id !== documentId) return <Loading what="document" />;
  const d = doc.data;
  const pageCount = d.pages.length;
  const requested = Number(params.get("page") ?? "1");
  const pageNumber = Number.isInteger(requested) && requested >= 1 && requested <= pageCount ? requested : 1;
  const current = d.pages.find((p) => p.page_number === pageNumber);
  const go = (n: number) => setParams({ page: String(Math.min(Math.max(n, 1), pageCount)) });

  return (
    <>
      <div className="trail">
        <Link to="/documents#register">
          <ArrowLeft size={16} /> Documents
        </Link>
        <StatusBadge status={d.status} />
        {d.is_synthetic && <SyntheticBadge />}
      </div>
      <PageHeader
        title={d.filename}
        subtitle={
          <>
            <span title={[d.status_detail, `SHA-256 ${d.sha256}`].filter(Boolean).join("\n")}>
              <DocTypeLabel doc={d} /> · {formatBytes(d.size_bytes)} · added {formatDateTime(d.ingested_at)}
            </span>
          </>
        }
        actions={
          <a className="btn" href={api.originalUrl(d.id, d.filename)} target="_blank" rel="noreferrer">
            Open original file <ArrowUpRight size={16} />
          </a>
        }
      />

      {d.status === "failed" && <ErrorNote message={d.status_detail ?? "Reading this document failed."} />}
      {d.status === "unsupported" && (
        <div className="note note-neutral">
          <strong>AURIS can’t read this file type yet.</strong> The file is saved and fingerprinted, but nothing
          was extracted from it, and it will not count in an appraisal. For a Word or similar file, save it as PDF
          and upload that instead.
        </div>
      )}

      {pageCount > 0 && (
        <div className="doc-layout">
          <nav className="card pages-nav" aria-label="Pages and sections">
            {d.toc && d.toc.length > 0 && (
              <>
                <h3>Sections</h3>
                <ul className="toc">
                  {d.toc.map((t, i) => (
                    <li key={i} style={{ paddingLeft: `${(t.level - 1) * 12}px` }}>
                      <button className="link" onClick={() => go(t.start_page)} title={t.title}>
                        <span className="toc-title">
                          {t.title === t.title.toUpperCase()
                            ? t.title.charAt(0) + t.title.slice(1).toLowerCase()
                            : t.title}
                        </span>
                        <span className="small muted">p.{t.start_page}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <h3>Pages</h3>
            <ul className="page-list">
              {d.pages.map((p) => (
                <li key={p.page_number}>
                  <button
                    className={`page-chip ${p.page_number === pageNumber ? "active" : ""} ${p.kind === "scanned" ? "scanned" : ""}`}
                    aria-current={pageNumber === p.page_number ? "page" : undefined}
                    onClick={() => go(p.page_number)}
                    title={`${p.kind}${p.page_label ? ` · printed page ${p.page_label}` : ""}`}
                  >
                    {p.page_number}
                  </button>
                </li>
              ))}
            </ul>
            {d.pages.some((p) => p.kind === "scanned") && (
              <p className="small muted">Highlighted numbers are scanned pages.</p>
            )}
          </nav>

          <section>
            <div className="row-between">
              <h2>
                Page {pageNumber} of {pageCount}
                {current?.page_label && (
                  <span className="muted small"> · printed “{current.page_label}”</span>
                )}
              </h2>
              <div>
                <button
                  className="btn btn-small"
                  onClick={() => go(pageNumber - 1)}
                  disabled={pageNumber <= 1}
                >
                  Previous
                </button>{" "}
                <button
                  className="btn btn-small"
                  onClick={() => go(pageNumber + 1)}
                  disabled={pageNumber >= pageCount}
                >
                  Next
                </button>
              </div>
            </div>
            {current?.section_path && current.section_path.length > 0 && (
              <p className="small muted">{current.section_path.join(" › ")}</p>
            )}
            {/* key: remount per page so selection and image state reset */}
            <PageViewer
              key={`${d.id}:${pageNumber}`}
              documentId={d.id}
              pageNumber={pageNumber}
              slide={/\.pptx$/i.test(d.filename)}
            />
          </section>
        </div>
      )}
    </>
  );
}
