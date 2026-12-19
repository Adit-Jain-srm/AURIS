import { useCanIngest, useIdentity } from "../Session";
import {
  ArrowRight,
  ChevronRight,
  ClipboardCheck,
  FileDown,
  CircleCheck,
  Clock3,
  Files,
  FileText,
  ListTree,
  Plus,
  ScanLine,
  TriangleAlert,
} from "lucide-react";
import { Link } from "react-router-dom";
import { api, type RunRead, type Stats } from "../api";
import {
  DocTypeLabel,
  EmptyState,
  ErrorNote,
  Loading,
  PageHeader,
  RunBadge,
  StatusBadge,
  SyntheticBadge,
} from "../components";
import { formatDateTime, isBusy, RUN_LABELS } from "../format";
import { useLoad } from "../hooks";
import { Contours } from "../landing/Contours";
import PaperStack from "../workbench/PaperStack";
import FileMark from "../workbench/FileMark";

function Summary({ stats: s, issues }: { stats: Stats; issues: number }) {
  const pending = (s.documents_by_status.extracting ?? 0) + (s.documents_by_status.registered ?? 0);
  const Status = issues ? TriangleAlert : pending || !s.documents ? Clock3 : CircleCheck;
  const message = issues
    ? `${issues} file ${issues === 1 ? "issue" : "issues"}`
    : pending
      ? "Reading documents"
      : s.documents
        ? "No file issues detected"
        : "No files to check";
  const metrics = [
    {
      icon: Files,
      label: "Documents registered",
      count: s.documents,
      hint: `${s.synthetic_documents} synthetic`,
    },
    { icon: FileText, label: "Pages read", count: s.pages, hint: `${s.scanned_pages} scanned` },
    { icon: ScanLine, label: "Evidence snippets", count: s.evidence, hint: "Linked to a page" },
    { icon: ListTree, label: "Appraisal runs", count: s.runs, hint: "All runs" },
  ];
  return (
    <section className="desk-summary" aria-label="Summary">
      <dl>
        {metrics.map(({ icon: Icon, label, count, hint }) => (
          <div key={label} title={hint}>
            <dt>
              <Icon size={17} aria-hidden="true" />
              {label}
            </dt>
            <dd key={count}>{count.toLocaleString("en-IN")}</dd>
          </div>
        ))}
      </dl>
      <div className={issues ? "file-check attention" : "file-check"}>
        <Status size={16} />
        {message}
        <span>
          {s.synthetic_documents} synthetic · {s.scanned_pages} scanned{" "}
          {s.scanned_pages === 1 ? "page" : "pages"}
        </span>
      </div>
    </section>
  );
}

function NextStep({ runs, hasDocuments }: { runs: RunRead[]; hasDocuments: boolean }) {
  const identity = useIdentity();
  const waiting = runs.filter((r) => r.status === "interrupted");
  const reviewer = identity?.role === "reviewer";
  const attention = runs.find(r => r.review_stage === (reviewer ? "submitted" : "rejected"));
  const run = attention ?? waiting[0] ?? runs[0];
  const stage = run?.review_stage;
  const goal = stage
    ? {
        title: {
          submitted: reviewer ? "A submission needs your decision" : "Submitted for independent review",
          rejected: "Returned by the reviewer",
          approved: "Reviewer approval recorded",
          released: "Release recorded",
          changed: "The appraisal changed after sign-off",
        }[stage],
        body: stage === "submitted" && reviewer
          ? "Check the draft and its policy conditions, then approve or reject with a reason."
          : "Inspect the latest decision, its rationale and the supporting evidence.",
        label: identity?.evaluation ? "Return to the case" : "Open review",
      }
    : identity?.evaluation && run
    ? {
        title: identity.role === "reviewer" ? "Review the submitted draft" : "Check the IPO figures",
        body: identity.role === "reviewer"
          ? "Inspect the analyst’s conditions and record your decision. Release is disabled in this case."
          : "Check the allocation letter and credit rating before submitting your draft.",
        label: "Return to the case",
      }
    : identity?.role === "reviewer"
    ? {
        title: run ? "Inspect the appraisal" : "No appraisals yet",
        body: "Check the evidence and review submissions from analysts.",
        label: run ? "Open review" : "View documents",
      }
    : waiting.length
    ? {
        title:
          waiting.length === 1 ? "One appraisal needs review" : `${waiting.length} appraisals need review`,
        body: "Compare the sources and record your decision.",
        label: "Review exceptions",
      }
    : run
      ? {
          title:
            run.status === "failed"
              ? "Check the failed run"
              : run.status === "completed"
                ? "Your drafts are ready"
                : "Appraisal in progress",
          body:
            run.status === "failed"
              ? "Inspect the run details and check the source files."
              : run.status === "completed"
                ? "Check the cited figures and review the drafts before release."
                : "Follow the latest run as it reads the source documents.",
          label: "Open latest run",
        }
      : {
          title: "Start an IPO appraisal",
          body: hasDocuments
            ? "Select documents from the same offer and start a run."
            : "Add an offer document, price notice and supporting files to get started.",
          label: hasDocuments ? "Select documents" : "Add documents",
        };

  return (
    <section className="next-step">
      <Contours />
      <div className="step-body">
        {run && (
          <div className="step-id">
            Run {run.id.slice(0, 8)} <span /> {run.document_ids.length}{" "}
            {run.document_ids.length === 1 ? "document" : "documents"}
          </div>
        )}
        <h2 aria-live="polite">{goal.title}</h2>
        <p>{goal.body}</p>
        <Link className="btn" to={run ? "/runs/" + run.id + (stage ? "?tab=review" : "") : "/documents"}>
          {goal.label}
          <ArrowRight size={17} />
        </Link>
      </div>
      <PaperStack />
    </section>
  );
}

function RecentHeading({ title, to }: { title: string; to: string }) {
  return (
    <div className="recent-head">
      <h2>{title}</h2>
      <Link to={to} aria-label={`View all ${to.slice(1).split("#")[0]}`}>
        View all <ArrowRight size={16} />
      </Link>
    </div>
  );
}

function RecentRuns({ runs }: { runs: RunRead[] }) {
  return (
    <section className="recent-runs">
      <RecentHeading title="Recent runs" to="/runs" />
      {!runs.length && (
        <EmptyState title="No runs yet">
          An analyst can start an appraisal from <Link to="/documents">Documents</Link>.
        </EmptyState>
      )}
      <ul className="desk-list">
        {runs.slice(0, 5).map((r) => (
          <li key={r.id}>
            <Link to={`/runs/${r.id}`} aria-label={`Open run ${r.id.slice(0, 8)}, ${RUN_LABELS[r.status]}`}>
              <div className="recent-run-body">
                <div>
                  <strong>Run {r.id.slice(0, 8)}</strong>
                  <RunBadge status={r.status} />
                </div>
                <span>
                  {r.document_ids.length} {r.document_ids.length === 1 ? "document" : "documents"} ·{" "}
                  {formatDateTime(r.created_at)}
                </span>
              </div>
              <ChevronRight aria-hidden="true" size={17} />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Dashboard() {
  const canIngest = useCanIngest();
  const docs = useLoad(api.documents, [], (list) => list.some((d) => isBusy(d.status)));
  const runs = useLoad(api.runs, [], (list) =>
    list.some((r) => r.status === "created" || r.status === "running"),
  );
  const stats = useLoad(api.stats, [docs.data?.some((d) => isBusy(d.status)) ?? false]);
  if (stats.error) return <ErrorNote message={stats.error} onRetry={stats.reload} />;
  if (!stats.data) return <Loading what="dashboard" />;
  const s = stats.data;
  const failed = s.documents_by_status["failed"] ?? 0;
  const unsupported = s.documents_by_status.unsupported ?? 0;
  const attention = s.pages_needing_ocr_review + failed + unsupported;
  const recent = (docs.data ?? []).slice(0, 5);
  const latest = runs.data?.find((r) => r.status === "completed" || r.status === "interrupted");
  return (
    <div className="overview">
      <PageHeader
        title="Dashboard"
        actions={
          canIngest && (
            <Link className="btn btn-primary" to="/documents">
              <Plus size={18} /> Add document
            </Link>
          )
        }
      />
      <div className="desk-split">
        {runs.error ? (
          <ErrorNote message={runs.error} onRetry={runs.reload} />
        ) : runs.data ? (
          <NextStep runs={runs.data} hasDocuments={s.documents > 0} />
        ) : (
          <Loading what="recent activity" />
        )}
        <Summary stats={s} issues={attention} />
      </div>
      {attention > 0 && (
        <div className="note note-warn" role="status">
          {s.pages_needing_ocr_review > 0 &&
            `${s.pages_needing_ocr_review} scanned page(s) could not be read by OCR. `}
          {failed > 0 && `${failed} document(s) failed to read. `}
          {unsupported > 0 && `${unsupported} unsupported file${unsupported === 1 ? "" : "s"}. `}
          Open <Link to="/documents#register">Documents</Link> to review them.
        </div>
      )}
      <div className="desk-split recent-work">
        <section>
          <RecentHeading title="Latest documents" to="/documents#register" />
          {docs.error && <ErrorNote message={docs.error} onRetry={docs.reload} />}
          {!docs.data && !docs.error && <Loading what="documents" />}
          {docs.data && !recent.length && (
            <EmptyState title="No documents yet">
              {canIngest ? <>Upload a file on the <Link to="/documents">Documents</Link> page or{" "}</> :
                <>Waiting for analyst uploads. You can </>}
              <Link to="/#outputs">explore synthetic drafts</Link>.
            </EmptyState>
          )}
          <ul className="desk-list recent-documents">
            {recent.map((d) => (
              <li key={d.id}>
                <Link to={`/documents/${d.id}`} aria-label={d.filename}>
                  <FileMark name={d.filename} />
                  <div className="file-name">
                    <div>
                      <strong>{d.filename}</strong> {d.is_synthetic && <SyntheticBadge />}
                    </div>
                    <span>
                      <DocTypeLabel doc={d} /> · {d.page_count ?? "–"} {d.page_count === 1 ? "page" : "pages"}
                    </span>
                  </div>
                  <StatusBadge status={d.status} />
                  <time dateTime={d.ingested_at} title={formatDateTime(d.ingested_at)}>
                    {new Date(d.ingested_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}
                  </time>
                  <ChevronRight aria-hidden="true" size={17} />
                </Link>
              </li>
            ))}
          </ul>
        </section>
        <div className="side-stack">
          {runs.data && <RecentRuns runs={runs.data} />}
          <section className="shortcuts" aria-label="Shortcuts">
            <h2>Shortcuts</h2>
            <ul>
              {latest && (
                <li>
                  <Link to={`/runs/${latest.id}?tab=review`}>
                    <ClipboardCheck size={18} aria-hidden="true" />
                    <span>Continue the review</span>
                    <ChevronRight size={16} aria-hidden="true" />
                  </Link>
                </li>
              )}
              <li>
                <Link to="/reports">
                  <FileDown size={18} aria-hidden="true" />
                  <span>Download the drafts</span>
                  <ChevronRight size={16} aria-hidden="true" />
                </Link>
              </li>
              <li>
                <Link to="/documents">
                  <Files size={18} aria-hidden="true" />
                  <span>All source documents</span>
                  <ChevronRight size={16} aria-hidden="true" />
                </Link>
              </li>
            </ul>
          </section>
        </div>
      </div>
    </div>
  );
}
