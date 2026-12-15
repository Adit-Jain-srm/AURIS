import { Link } from "react-router-dom";
import { api } from "../api";
import { EmptyState, ErrorNote, Loading, PageHeader, RunBadge } from "../components";
import { formatDateTime, shortHash } from "../format";
import { useLoad } from "../hooks";

export default function Runs() {
  const runs = useLoad(api.runs, [], (list) => list.some((r) => r.status === "created" || r.status === "running"));

  return (
    <>
      <PageHeader
        title="Runs"
        subtitle="Each run is one pass of the appraisal workflow. Its manifest records exactly which files and versions it used."
      />
      {runs.error && <ErrorNote message={runs.error} onRetry={runs.reload} />}
      {!runs.data && !runs.error && <Loading what="runs" />}
      {runs.data?.length === 0 && (
        <EmptyState title="No runs yet">
          Select documents on the <Link to="/documents">Documents</Link> page and start a run.
        </EmptyState>
      )}
      {runs.data?.map((run) => (
        <article className="card" key={run.id}>
          <div className="row-between">
            <h3>
              <Link to={`/runs/${run.id}`}>
                Run <code>{run.id.slice(0, 8)}</code>
              </Link>
            </h3>
            <RunBadge status={run.status} />
          </div>
          <p className="small muted">
            Started {formatDateTime(run.created_at)} · finished {formatDateTime(run.finished_at)} ·{" "}
            {run.document_ids.length} document(s)
          </p>
          {run.error && <ErrorNote message={run.error} />}
          {run.manifest && (
            <>
              <p className="small">
                {run.manifest.workflow_version} · {run.manifest.ingest_version} · OCR:{" "}
                {run.manifest.ocr_engine ?? "none"}
              </p>
              <ul className="small">
                {run.manifest.documents.map((d) => (
                  <li key={d.document_id}>
                    <Link to={`/documents/${d.document_id}`}>{d.filename}</Link> · <code>{shortHash(d.sha256)}</code>{" "}
                    · {d.status}
                  </li>
                ))}
              </ul>
              {run.manifest.issues.length > 0 ? (
                <div className="note note-warn">
                  <strong>Issues to review</strong>
                  <ul>
                    {run.manifest.issues.map((issue) => (
                      <li key={issue}>{issue}</li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="small muted">No ingestion issues recorded.</p>
              )}
            </>
          )}
        </article>
      ))}
    </>
  );
}
