import { ArrowLeft, Download, FileSpreadsheet, FileText, ListChecks, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useIdentity } from "../Session";
import { api, demo, factsApi, type ExceptionRow, type FieldRow, type FieldSpecInfo } from "../api";
import { Badge, EmptyState, ErrorNote, Loading, PageHeader, RunBadge } from "../components";
import { formatDateTime, formatValue, GROUP_LABELS, methodLabel, SEVERITY_LABELS, SEVERITY_ORDER } from "../format";
import { useLoad } from "../hooks";
import Calculations from "./Calculations";
import Review from "./Review";

const tabs = { review: "Review", facts: "Facts", exceptions: "Exceptions", coverage: "Coverage", calculations: "Calculations" };
type Tab = keyof typeof tabs;

function sourceLink(f: Pick<FieldRow, "document_id" | "page_number" | "evidence_id">): string | null {
  if (!f.document_id || !f.page_number) return null;
  const evidence = f.evidence_id ? `&evidence=${f.evidence_id}` : "";
  return `/documents/${f.document_id}?page=${f.page_number}${evidence}`;
}

function StatusBadge({ status }: { status: FieldRow["validation_status"] }) {
  if (status === "valid") return <Badge tone="good">Agreed</Badge>;
  if (status === "needs_review") return <Badge tone="warn">Needs review</Badge>;
  if (status === "placeholder") return <Badge tone="neutral">Blank</Badge>;
  if (status === "superseded") return <Badge tone="neutral">Older version</Badge>;
  return <Badge tone="neutral">{status}</Badge>;
}

function Sources({ fieldId, names, specLabel }: { fieldId: string; names: Map<string, string>; specLabel: string }) {
  const detail = useLoad(() => factsApi.fieldDetail(fieldId), [fieldId]);
  if (detail.error) return <ErrorNote message={detail.error} />;
  if (!detail.data) return <Loading what="sources" />;
  const rows = [
    ...(detail.data.selected ? [{ row: detail.data.selected, role: "Chosen" }] : []),
    ...detail.data.supporting.map((row) => ({ row, role: "Agrees" })),
    ...detail.data.competing.map((row) => ({ row, role: "Disagrees" })),
  ];
  return (
    <div className="sources" role="region" aria-label={`Sources for ${specLabel}`}>
      <table className="table">
        <thead>
          <tr>
            <th>Reading</th>
            <th>Value as printed</th>
            <th>Normalised</th>
            <th>Document</th>
            <th>Read by</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ row, role }) => {
            const link = sourceLink(row);
            return (
              <tr key={row.id}>
                <td>
                  <Badge tone={role === "Disagrees" ? "bad" : role === "Chosen" ? "info" : "good"}>{role}</Badge>
                </td>
                <td>
                  <code>{row.raw_value || "-"}</code> {row.original_unit && row.original_unit !== "text" ? row.original_unit : ""}
                </td>
                <td>{formatValue(row)}</td>
                <td>
                  {link ? <Link to={link}>{names.get(row.document_id ?? "") ?? "document"} p.{row.page_number}</Link> : "-"}
                </td>
                <td>{methodLabel(row.method, row.confidence)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {detail.data.supporting.length === 0 && detail.data.competing.length === 0 && (
        <p className="small muted">Only one document states this fact.</p>
      )}
    </div>
  );
}

function Facts({ runId, specs }: { runId: string; specs: Map<string, FieldSpecInfo> }) {
  const fields = useLoad(() => factsApi.fields(runId), [runId]);
  const docs = useLoad(api.documents, []);
  const [group, setGroup] = useState("all");
  const [query, setQuery] = useState("");
  const [onlyReview, setOnlyReview] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const names = useMemo(() => new Map((docs.data ?? []).map((d) => [d.id, d.filename])), [docs.data]);

  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (fields.data ?? []).filter((f) => {
      const spec = specs.get(f.field_key);
      if (group !== "all" && spec?.group !== group) return false;
      if (onlyReview && f.validation_status !== "needs_review") return false;
      if (!needle) return true;
      return [spec?.label, f.field_key, f.entity, f.period, f.raw_value, f.value_text]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(needle));
    });
  }, [fields.data, specs, group, query, onlyReview]);

  if (fields.error) return <ErrorNote message={fields.error} onRetry={fields.reload} />;
  if (!fields.data) return <Loading what="facts" />;
  if (fields.data.length === 0)
    return (
      <EmptyState title="No facts yet">The run has not produced any facts. It needs documents of the supported types.</EmptyState>
    );

  return (
    <>
      <div className="toolbar">
        <label>
          Group
          <select value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="all">All groups</option>
            {Object.entries(GROUP_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Search
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="field, entity, value…" />
        </label>
        <label className="check">
          <input type="checkbox" checked={onlyReview} onChange={(e) => setOnlyReview(e.target.checked)} />
          Needs review only
        </label>
        <span className="muted small">{rows.length} of {fields.data.length} facts</span>
      </div>
      <div className="table-wrap" role="region" aria-label="Extracted facts" tabIndex={0}>
        <table className="table facts">
          <thead>
            <tr>
              <th>Field</th>
              <th>Value</th>
              <th>Period</th>
              <th>About</th>
              <th>Source</th>
              <th>Status</th>
              <th aria-label="Compare" />
            </tr>
          </thead>
          <tbody>
            {rows.map((f) => {
              const spec = specs.get(f.field_key);
              const link = sourceLink(f);
              return (
                <FactRow key={f.id} open={open === f.id} onToggle={() => setOpen(open === f.id ? null : f.id)} colSpan={7}
                  detail={<Sources fieldId={f.id} names={names} specLabel={spec?.label ?? f.field_key} />}>
                  <td>
                    <strong>{spec?.label ?? f.field_key}</strong>
                    <div className="small muted">
                      <code>{f.field_key}</code>
                    </div>
                  </td>
                  <td className="num">{formatValue(f)}</td>
                  <td>{f.period ?? "-"}</td>
                  <td>{f.entity ?? "-"}</td>
                  <td>
                    {link ? <Link to={link}>{names.get(f.document_id ?? "") ?? "document"} p.{f.page_number}</Link> : "-"}
                  </td>
                  <td>
                    <StatusBadge status={f.validation_status} />
                  </td>
                </FactRow>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

function FactRow({ children, open, onToggle, detail, colSpan }: { children: React.ReactNode; open: boolean; onToggle: () => void; detail: React.ReactNode; colSpan: number }) {
  return (
    <>
      <tr className={open ? "row-open" : ""}>
        {children}
        <td>
          <button className="btn btn-small" onClick={onToggle} aria-expanded={open}>
            {open ? "Hide sources" : "Sources"}
          </button>
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={colSpan + 1}>{detail}</td>
        </tr>
      )}
    </>
  );
}

function ExceptionCard({ e }: { e: ExceptionRow }) {
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  async function open() {
    setError(null);
    try {
      const first = e.evidence_ids[0];
      if (!first) return;
      const evidence = await factsApi.evidence(first);
      navigate(`/documents/${evidence.document_id}?page=${evidence.page_number}&evidence=${evidence.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }
  const tone = e.severity === "blocking" || e.severity === "critical" ? "bad" : e.severity === "conditional" ? "warn" : "neutral";
  return (
    <article className="card exception">
      <div className="row-between">
        <h3>{e.title}</h3>
        <Badge tone={tone}>{SEVERITY_LABELS[e.severity]}</Badge>
      </div>
      <p>{e.detail}</p>
      <p className="small muted">
        {e.kind.replace(/_/g, " ")}
        {e.field_key && (
          <>
            {" · "}
            <code>{e.field_key}</code>
          </>
        )}
        {" · "}
        {e.candidate_ids.length} reading(s) involved
      </p>
      {e.evidence_ids.length > 0 && (
        <button className="btn btn-small" onClick={open}>
          Open source
        </button>
      )}
      {error && <ErrorNote message={error} />}
    </article>
  );
}

function Exceptions({ runId }: { runId: string }) {
  const exceptions = useLoad(() => factsApi.exceptions(runId), [runId]);
  if (exceptions.error) return <ErrorNote message={exceptions.error} onRetry={exceptions.reload} />;
  if (!exceptions.data) return <Loading what="exceptions" />;
  if (exceptions.data.length === 0)
    return <EmptyState title="No exceptions">Every check passed and every mandatory fact was found.</EmptyState>;
  const sorted = [...exceptions.data].sort((a, b) => (SEVERITY_ORDER[a.severity] ?? 9) - (SEVERITY_ORDER[b.severity] ?? 9));
  return (
    <>
      {sorted.map((e) => (
        <ExceptionCard key={e.id} e={e} />
      ))}
    </>
  );
}

function CoverageTab({ runId }: { runId: string }) {
  const coverage = useLoad(() => factsApi.coverage(runId), [runId]);
  if (coverage.error) return <ErrorNote message={coverage.error} onRetry={coverage.reload} />;
  if (!coverage.data) return <Loading what="coverage" />;
  const c = coverage.data;
  return (
    <>
      <p>
        <strong>
          {c.mandatory_found} of {c.mandatory_total}
        </strong>{" "}
        mandatory fields have an agreed value.
      </p>
      <ul className="bars">
        {c.by_group.map((g) => (
          <li key={g.group}>
            <span>{GROUP_LABELS[g.group] ?? g.group}</span>
            <progress value={g.found} max={g.total} aria-label={`${g.group} coverage`} />
            <span className="small">
              {g.found}/{g.total}
            </span>
          </li>
        ))}
      </ul>
      {c.missing.length > 0 && (
        <div className="note note-bad">
          <div>
            <strong>Missing mandatory fields</strong>
            <ul>
              {c.missing.map((m) => (
                <li key={m.key}>
                  {m.label} <code>{m.key}</code>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </>
  );
}

export default function RunDetail() {
  const { runId = "" } = useParams();
  const [query, setQuery] = useSearchParams();
  const tab = (Object.keys(tabs) as Tab[]).find((key) => key === query.get("tab"));
  function setTab(key: Tab) {
    if (key === tab) return;
    const next = new URLSearchParams(query);
    next.set("tab", key);
    setQuery(next, { preventScrollReset: true });
  }
  const run = useLoad(
    () => factsApi.run(runId),
    [runId],
    (r) => r.status === "created" || r.status === "running",
  );
  const identity = useIdentity();
  const catalog = useLoad(factsApi.catalog, []);
  const coverage = useLoad(() => factsApi.coverage(runId), [runId, run.data?.status]);
  const specs = useMemo(() => new Map((catalog.data ?? []).map((s) => [s.key, s])), [catalog.data]);

  if (run.error) return <ErrorNote message={run.error} onRetry={run.reload} />;
  if (!run.data || run.data.id !== runId) return <Loading what="run" />;
  const r = run.data;
  // A run that finished its workflow, or waits at its review gate, has results to work on.
  const settled = r.status === "completed" || r.status === "interrupted";
  const reviewFirst = r.status === "interrupted" || identity?.evaluation || identity?.role === "reviewer";
  const chosen: Tab = tab ?? (reviewFirst ? "review" : "facts");
  const activeTab = (chosen === "calculations" || chosen === "review") && !settled ? "facts" : chosen;
  const open = coverage.data?.open_exceptions ?? {};
  const blocking = (open["blocking"] ?? 0) + (open["critical"] ?? 0);

  return (
    <>
      <div className="trail">
        <Link to="/runs">
          <ArrowLeft size={16} /> Runs
        </Link>
        <RunBadge status={r.status} />
      </div>
      <PageHeader
        title={`Run ${r.id.slice(0, 8)}`}
        subtitle={
          <>
            Started {formatDateTime(r.created_at)} · {r.document_ids.length}{" "}
            {r.document_ids.length === 1 ? "document" : "documents"} · extraction{" "}
            {r.manifest?.extraction?.extraction_version ?? "–"}
          </>
        }
        actions={
          settled && (
            <div className="run-downloads" role="group" aria-label="Download drafts">
              <a
                className="btn btn-small"
                href={api.exportUrl(r.id, "ipo-working")}
                aria-label="IPO Working (XLSX)"
                download
              >
                <FileSpreadsheet size={16} />
                IPO Working
              </a>
              <a
                className="btn btn-small"
                href={api.exportUrl(r.id, "ic-note")}
                aria-label="Draft IC Note (DOCX)"
                download
              >
                <FileText size={16} />
                Draft IC Note
              </a>
              {!demo && (
                <a
                  className="btn btn-small"
                  href={api.exportUrl(r.id, "ic-note-pdf")}
                  aria-label="Draft IC Note (PDF)"
                  download
                >
                  <FileText size={16} />
                  IC Note PDF
                </a>
              )}
              <a
                className="btn btn-small"
                href={api.exportUrl(r.id, "exceptions-compliance")}
                aria-label="Exceptions and compliance (XLSX)"
                download
              >
                <ListChecks size={16} />
                Exceptions
              </a>
              <a
                className="btn btn-small btn-primary"
                href={api.exportUrl(r.id, "audit")}
                aria-label="Audit package (ZIP)"
                download
              >
                <Download size={16} />
                Audit package
              </a>
            </div>
          )
        }
      />
      {r.status === "running" || r.status === "created" ? (
        <Loading what="results (the run is still reading documents)" />
      ) : (
        <>
          <section className="tiles run-totals" aria-label="Run summary">
            <div className="tile">
              <span className="tile-value">{coverage.data?.canonical ?? "-"}</span>
              <span className="tile-label">Facts</span>
              <span className="tile-hint small muted">from {coverage.data?.candidates ?? "-"} readings</span>
            </div>
            <div className={`tile ${coverage.data?.needing_review ? "tile-warn" : ""}`}>
              <span className="tile-value">{coverage.data?.needing_review ?? "-"}</span>
              <span className="tile-label">Need review</span>
            </div>
            <div className={`tile ${blocking ? "tile-warn" : ""}`}>
              <span className="tile-value">{coverage.data ? blocking : "–"}</span>
              <span className="tile-label">Serious exceptions</span>
              <span className="tile-hint small muted">
                {coverage.data && (
                  <>
                    {open["conditional"] ?? 0} conditional · {open["informational"] ?? 0} info
                  </>
                )}
              </span>
            </div>
            <div className="tile">
              <span className="tile-value">
                {coverage.data ? `${coverage.data.mandatory_found}/${coverage.data.mandatory_total}` : "-"}
              </span>
              <span className="tile-label">Mandatory fields</span>
            </div>
          </section>
          {coverage.error && <ErrorNote message={coverage.error} onRetry={coverage.reload} />}
          {r.manifest?.review_required && (
            <div className="review-caution" role="status">
              <ShieldAlert size={19} />
              <span>
                Draft rules require authorised validation. Review all exceptions before relying on this run.
                Nothing here is an approval.
              </span>
            </div>
          )}
          <div
            className="tabs"
            role="tablist"
            aria-label="Run details"
            onKeyDown={(e) => {
              if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
              const controls = Array.from(e.currentTarget.querySelectorAll("button"));
              const pos = controls.indexOf(e.target as HTMLButtonElement);
              const index =
                e.key === "Home"
                  ? 0
                  : e.key === "End"
                    ? controls.length - 1
                    : (pos + (e.key === "ArrowLeft" ? -1 : 1) + controls.length) % controls.length;
              e.preventDefault();
              controls[index]?.focus();
              controls[index]?.click();
            }}
          >
            {(Object.keys(tabs) as Tab[]).map((t) => {
              if ((t === "calculations" || t === "review") && !settled) return null;
              return (
                <button
                  key={t}
                  role="tab"
                  tabIndex={activeTab === t ? 0 : -1}
                  aria-selected={activeTab === t}
                  className={activeTab === t ? "tab active" : "tab"}
                  onClick={() => setTab(t)}
                >
                  {tabs[t]}
                </button>
              );
            })}
          </div>
          {activeTab === "review" && (
            <Review
              run={r}
              specs={specs}
              onRunChanged={() => {
                run.reload();
                coverage.reload();
              }}
            />
          )}
          {activeTab === "facts" && <Facts runId={r.id} specs={specs} />}
          {activeTab === "exceptions" && <Exceptions runId={r.id} />}
          {activeTab === "coverage" && <CoverageTab runId={r.id} />}
          {activeTab === "calculations" && <Calculations key={r.id} runId={r.id} />}
        </>
      )}
    </>
  );
}
