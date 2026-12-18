import { useEffect } from "react";
import { ArrowUpRight, Download } from "lucide-react";
import { Contours } from "../landing/Contours";
import FileMark from "../workbench/FileMark";
import { Link, useSearchParams } from "react-router-dom";
import { api, demo, type ExportKind, type RunRead } from "../api";
import { EmptyState, ErrorNote, Loading, PageHeader } from "../components";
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
    name: "Audit package",
    kind: "audit",
    format: "ZIP",
    contents:
      "All three drafts, source hashes, field and page references, review history and file checksums.",
  },
  {
    name: "IPO Working (XLSX)",
    kind: "ipo-working",
    format: "XLSX",
    contents: "IPO Summary and IPO working, plus five sheets covering sources, financials and policy checks.",
  },
  {
    name: "Draft IC Note (DOCX)",
    kind: "ic-note",
    format: "DOCX",
    contents: "Cited appraisal and policy outcomes with space for a recommendation and sign-off.",
  },
  {
    name: "Draft IC Note (PDF)",
    kind: "ic-note-pdf",
    format: "PDF",
    contents: "The same note as the Word file, ready to read or print, with a draft banner and page number on every page.",
  },
  {
    name: "Exceptions and compliance",
    kind: "exceptions-compliance",
    format: "XLSX",
    contents: "Review blocked calculations, policy checks and reviewer decisions by severity and status.",
  },
];

function runLabel(run: RunRead): string {
  return `Run ${run.id.slice(0, 8)} · ${run.status === "interrupted" ? "Paused for review" : "Completed"} · ${formatDateTime(run.finished_at ?? run.created_at)} · ${run.document_ids.length} ${run.document_ids.length === 1 ? "document" : "documents"}`;
}

export default function Reports() {
  const runs = useLoad(api.runs, []);
  const available = (runs.data ?? []).filter((r) => r.status === "completed" || r.status === "interrupted");
  const [params, setParams] = useSearchParams();
  const chosen = params.get("run");
  const run = chosen === null ? available[0] : available.find((r) => r.id === chosen);
  // Pin the initial choice too. A newer run may finish while the reviewer is away.
  useEffect(() => {
    if (chosen === null && run) setParams({ run: run.id }, { replace: true, preventScrollReset: true });
  }, [chosen, run, setParams]);

  return (
    <>
      <PageHeader title="Reports" subtitle="Download drafts from a completed run or one paused for review." />
      <div className="export-note" role="status">
        All exports are <strong>DRAFT</strong> and require human review. A <strong>SYNTHETIC</strong> label
        means the run includes test data. Policy checks without a recorded result show{" "}
        <strong>not evaluated</strong>.
      </div>

      {runs.error && <ErrorNote message={runs.error} onRetry={runs.reload} />}
      {!runs.data && !runs.error && <Loading what="runs" />}
      {runs.data && available.length === 0 && (
        <EmptyState title="No completed runs yet">
          Start a run from the <Link to="/documents">Documents</Link> page. Drafts become available at the
          review step.
        </EmptyState>
      )}
      <div className="export-select">
        {available.length > 0 && (
          <label className="run-picker">
            Run to export
            <select
              value={run?.id ?? ""}
              onChange={(e) => setParams({ run: e.target.value }, { preventScrollReset: true })}
            >
              {!run && (
                <option value="" disabled>
                  Run unavailable. Choose another run
                </option>
              )}
              {available.map((r) => (
                <option key={r.id} value={r.id}>
                  {runLabel(r)}
                </option>
              ))}
            </select>
          </label>
        )}

        {run && (
          <Link className="back-run" to={`/runs/${run.id}`}>
            Inspect this run <ArrowUpRight size={16} />
          </Link>
        )}
      </div>
      <div className="report-cards">
        {DELIVERABLES.filter((item) => !(demo && item.kind === "ic-note-pdf")).map((item) => (
          <article key={item.kind} className={item.kind === "audit" ? "audit-pack" : "draft-file"}>
            {item.kind === "audit" && <Contours />}
            <FileMark name={item.format} />
            <div>
              <h3>{item.name}</h3>
              <p>{item.contents}</p>
            </div>
            {run ? (
              <a
                className="btn"
                href={api.exportUrl(run.id, item.kind)}
                download
                aria-label={`Download ${item.name}`}
              >
                <Download size={16} aria-hidden="true" /> Download
              </a>
            ) : (
              <button className="btn" disabled title="Needs a completed or paused run">
                Download
              </button>
            )}
          </article>
        ))}
      </div>
    </>
  );
}
