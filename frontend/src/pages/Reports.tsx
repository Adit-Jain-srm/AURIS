import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type ExportKind, type RunRead } from "../api";
import { Badge, EmptyState, ErrorNote, Loading, PageHeader } from "../components";
import { formatDateTime } from "../format";
import { useLoad } from "../hooks";

interface Deliverable {
  name: string;
  contents: string;
  kind: ExportKind;
  format: string;
}

const DELIVERABLES: Deliverable[] = [
  {
    name: "IPO Working (XLSX)",
    kind: "ipo-working",
    format: "XLSX",
    contents:
      "Review the issue summary, cited facts, financials by period, policy checks and exceptions across five sheets.",
  },
  {
    name: "Draft IC Note (DOCX)",
    kind: "ic-note",
    format: "DOCX",
    contents:
      "Read the cited appraisal and recorded policy outcomes. The recommendation and sign-off fields are left for the reviewer.",
  },
  {
    name: "Exceptions and compliance",
    kind: "exceptions-compliance",
    format: "XLSX",
    contents: "Filter exceptions by severity and status. Inspect blocked calculations, policy checks and the reasons reviewers recorded.",
  },
  {
    name: "Audit package",
    kind: "audit",
    format: "ZIP",
    contents: "Download all three drafts together with source hashes, field and page references, review history and a manifest of file checksums.",
  },
];

function runLabel(run: RunRead): string {
  return `Run ${run.id.slice(0, 8)} · ${formatDateTime(run.finished_at ?? run.created_at)} · ${run.document_ids.length} document(s)`;
}

export default function Reports() {
  const runs = useLoad(api.runs, []);
  const completed = (runs.data ?? []).filter((r) => r.status === "completed");
  const [chosen, setChosen] = useState<string>("");
  const run = completed.find((r) => r.id === chosen) ?? completed[0] ?? null;

  return (
    <>
      <PageHeader
        title="Reports"
        subtitle="Select a completed run to download its drafts or inspect the evidence behind them."
      />
      <div className="note note-neutral" role="status">
        All exports are <strong>DRAFT</strong> and require human review. A <strong>SYNTHETIC</strong> label means
        the run includes test data. Policy checks without a recorded result show <strong>not evaluated</strong>.
      </div>

      {runs.error && <ErrorNote message={runs.error} onRetry={runs.reload} />}
      {!runs.data && !runs.error && <Loading what="runs" />}
      {runs.data && completed.length === 0 && (
        <EmptyState title="No completed runs yet">
          Start a run from the <Link to="/documents">Documents</Link> page. Exports become available once it completes.
        </EmptyState>
      )}
      {run && (
        <label className="run-picker">
          Run to export
          <select value={run.id} onChange={(e) => setChosen(e.target.value)}>
            {completed.map((r) => (
              <option key={r.id} value={r.id}>
                {runLabel(r)}
              </option>
            ))}
          </select>
        </label>
      )}

      <div className="cards report-cards">
        {DELIVERABLES.map((item) => (
          <article className="card" key={item.name}>
            <div className="row-between">
              <h3>{item.name}</h3>
              <Badge tone="info">{item.format}</Badge>
            </div>
            <p className="muted">{item.contents}</p>
            {run ? (
              <a className="btn btn-primary" href={api.exportUrl(run.id, item.kind)} download aria-label={`Download ${item.name}`}>
                Download
              </a>
            ) : (
              <button className="btn" disabled title="Needs a completed run">
                Download
              </button>
            )}
          </article>
        ))}
      </div>
    </>
  );
}
