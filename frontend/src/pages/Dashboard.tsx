import { Link } from "react-router-dom";
import { api } from "../api";
import { DocTypeLabel, EmptyState, ErrorNote, Loading, PageHeader, StatusBadge } from "../components";
import { formatDateTime, isBusy } from "../format";
import { useLoad } from "../hooks";

function Tile({ label, value, hint, tone }: { label: string; value: number; hint?: string; tone?: "warn" }) {
  return (
    <div className={`tile ${tone ? `tile-${tone}` : ""}`}>
      <span className="tile-value">{value.toLocaleString()}</span>
      <span className="tile-label">{label}</span>
      {hint && <span className="tile-hint small muted">{hint}</span>}
    </div>
  );
}

export default function Dashboard() {
  const stats = useLoad(api.stats, [], undefined);
  const docs = useLoad(api.documents, [], (list) => list.some((d) => isBusy(d.status)));

  if (stats.error) return <ErrorNote message={stats.error} onRetry={stats.reload} />;
  if (!stats.data) return <Loading what="dashboard" />;
  const s = stats.data;
  const failed = s.documents_by_status["failed"] ?? 0;
  const attention = s.pages_needing_ocr_review + failed;
  const recent = (docs.data ?? []).slice(0, 6);

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle="Where the Tonbo appraisal packet stands. Counts come straight from the database."
      />
      <section className="tiles" aria-label="Summary">
        <Tile label="Documents registered" value={s.documents} hint={`${s.synthetic_documents} synthetic`} />
        <Tile label="Pages read" value={s.pages} />
        <Tile label="Scanned pages" value={s.scanned_pages} hint="read with OCR" />
        <Tile label="Evidence snippets" value={s.evidence} hint="each with page + box" />
        <Tile label="Runs" value={s.runs} />
        <Tile label="Needs attention" value={attention} tone={attention ? "warn" : undefined} hint="OCR gaps + failed files" />
      </section>

      {attention > 0 && (
        <div className="note note-warn" role="status">
          {s.pages_needing_ocr_review > 0 &&
            `${s.pages_needing_ocr_review} scanned page(s) could not be read by OCR. `}
          {failed > 0 && `${failed} document(s) failed to read. `}
          Open <Link to="/documents">Documents</Link> to review them.
        </div>
      )}

      <section>
        <h2>Latest documents</h2>
        {docs.error && <ErrorNote message={docs.error} onRetry={docs.reload} />}
        {docs.data && recent.length === 0 && (
          <EmptyState title="No documents yet">
            Upload the Tonbo packet (or the synthetic samples) on the <Link to="/documents">Documents</Link> page.
          </EmptyState>
        )}
        {recent.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>File</th>
                <th>Type</th>
                <th>Status</th>
                <th>Added</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((d) => (
                <tr key={d.id}>
                  <td>
                    <Link to={`/documents/${d.id}`}>{d.filename}</Link>
                  </td>
                  <td>
                    <DocTypeLabel doc={d} />
                  </td>
                  <td>
                    <StatusBadge status={d.status} />
                  </td>
                  <td>{formatDateTime(d.ingested_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section>
        <h2>What is built so far</h2>
        <ul className="checklist">
          <li className="done">Upload, fingerprint (SHA-256) and register documents</li>
          <li className="done">Read text-based PDF pages, keeping original page numbers</li>
          <li className="done">Detect scanned pages and read them with OCR, with image crops as proof</li>
          <li className="done">Extract structured fields with their source page, and flag conflicts, gaps and stale values</li>
          <li className="done">Draft IPO Working and IC Note exports (layout not yet checked against the approved templates)</li>
          <li className="done">Calculate metrics and inspect blocked results on a completed run</li>
          <li className="done">Export exceptions, compliance checks and a draft audit package</li>
          <li className="todo">Check the seven policy rules (Sprint 1 analytics)</li>
          <li className="todo">Review exceptions and approve (Sprint 2)</li>
        </ul>
      </section>
    </>
  );
}
