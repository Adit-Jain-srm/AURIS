import { useCanIngest } from "../Session";
import { ArrowRight, Files, Plus } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { EmptyState, ErrorNote, Loading, PageHeader, RunBadge } from "../components";
import { formatDateTime, shortHash } from "../format";
import { useLoad } from "../hooks";

export default function Runs() {
  const canIngest = useCanIngest();
  const runs = useLoad(api.runs, [], (list) =>
    list.some((r) => r.status === "created" || r.status === "running"),
  );

  return (
    <>
      <PageHeader
        title="Runs"
        subtitle={
          !canIngest
            ? "Inspect the appraisal, its sources and exceptions."
            : "Inspect an appraisal, review exceptions or pick up where a run paused."
        }
        actions={
          canIngest && (
            <Link className="btn btn-primary" to="/documents">
              <Plus size={17} /> Select documents
            </Link>
          )
        }
      />
      {runs.error && <ErrorNote message={runs.error} onRetry={runs.reload} />}
      {!runs.data && !runs.error && <Loading what="runs" />}
      {runs.data?.length === 0 && (
        <EmptyState title="No runs yet">
          {canIngest ? <>Select documents on the <Link to="/documents">Documents</Link> page and start a run.</>
            : "Appraisals will appear here once an analyst starts a run."}
        </EmptyState>
      )}
      {runs.data?.map((run) => (
        <article className="card run-summary" key={run.id}>
          <div className="run-strip">
            <span className="run-stack">
              <Files size={23} />
            </span>
            <div className="run-info">
              <div className="run-title">
                <h3>
                  <Link to={`/runs/${run.id}`}>
                    Run <code>{run.id.slice(0, 8)}</code>
                  </Link>
                </h3>
                <RunBadge status={run.status} />
                {run.review_stage && <span className="small muted">
                  {run.review_stage === "submitted" ? "Awaiting review" :
                    run.review_stage === "changed" ? "Sign-off invalidated" :
                    "Last decision · " + run.review_stage}
                </span>}
              </div>
              <p className="small muted">
                Started {formatDateTime(run.created_at)}
                {run.finished_at && <> · Finished {formatDateTime(run.finished_at)}</>} ·{" "}
                {run.document_ids.length} {run.document_ids.length === 1 ? "document" : "documents"}
              </p>
            </div>
            <Link className="btn" to={`/runs/${run.id}${run.review_stage ? "?tab=review" : ""}`}>
              {run.status === "interrupted" ? "Continue review" : "Inspect run"} <ArrowRight size={16} />
            </Link>
          </div>
          {run.error && <ErrorNote message={run.error} />}
          {run.manifest && (
            <details>
              <summary>
                Source files and versions
                <span>
                  {run.manifest.documents[0]?.filename}
                  {run.manifest.documents.length > 1 && ` + ${run.manifest.documents.length - 1} more`}
                </span>
              </summary>
              <p className="small">
                {run.manifest.workflow_version} · {run.manifest.ingest_version} · OCR:{" "}
                {run.manifest.ocr_engine ?? "none"}
              </p>
              <ul className="small">
                {run.manifest.documents.map((d) => (
                  <li key={d.document_id}>
                    <Link to={`/documents/${d.document_id}`}>{d.filename}</Link> ·{" "}
                    <code>{shortHash(d.sha256)}</code> · {d.status}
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
            </details>
          )}
        </article>
      ))}
    </>
  );
}
