import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type ExportKind, type RunRead } from "../api";
import { Badge, EmptyState, ErrorNote, Loading, PageHeader } from "../components";
import { formatDateTime } from "../format";
import { useLoad } from "../hooks";

interface Deliverable {
  name: string;
  contents: string;
  kind?: ExportKind;
  when?: string;
}

const DELIVERABLES: Deliverable[] = [
  {
    name: "IPO Working (XLSX)",
    kind: "ipo-working",
    contents:
      "Summary, every extracted fact with its page and evidence ID, the financials by period, the policy rules (not yet evaluated) and the open exceptions. Ratios and valuation come with the financial engine (Sprint 1, not built yet).",
  },
  {
    name: "Draft IC Note (DOCX)",
    kind: "ic-note",
    contents:
      "Issuer, issue, financials, anchor, rating and market sections built only from extracted facts with their sources, plus the policy table and blank recommendation fields. No AI-written narrative.",
  },
  {
    name: "Exception and compliance reports",
    contents: "Missing, conflicting, stale or low-confidence fields, and the outcome of every policy rule.",
    when: "Sprint 2",
  },
  {
    name: "Audit package",
    contents: "Source hashes, page lineage, reviewer changes, approvals and the run manifest.",
    when: "Sprint 2",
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
        subtitle="Draft exports built from a completed run's extracted facts. Code fills every cell; nothing is written by a model."
      />
      <div className="note note-neutral" role="status">
        Every export is labelled <strong>DRAFT</strong> and stays so until an authorised approver signs off. Runs on
        synthetic documents are labelled <strong>SYNTHETIC</strong>, and are not Tonbo results. The layout is a proposed
        mapping that has not yet been checked against an approved sample template. Policy rules
        are listed but <strong>not evaluated</strong> yet.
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

      <div className="cards">
        {DELIVERABLES.map((item) => (
          <article className="card" key={item.name}>
            <div className="row-between">
              <h3>{item.name}</h3>
              {item.kind ? <Badge tone="info">Draft template</Badge> : <Badge tone="neutral">Planned · {item.when}</Badge>}
            </div>
            <p className="muted">{item.contents}</p>
            {item.kind && run ? (
              <a className="btn btn-primary" href={api.exportUrl(run.id, item.kind)} download>
                Download
              </a>
            ) : (
              <button className="btn" disabled title={item.kind ? "Needs a completed run" : "Not built yet"}>
                Download
              </button>
            )}
          </article>
        ))}
      </div>
    </>
  );
}
