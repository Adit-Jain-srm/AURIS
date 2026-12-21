import { ArrowLeft, Download, FileSpreadsheet, FileText, ListChecks, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useIdentity } from "../Session";
import { api, demo, factsApi, type ExceptionRow, type FieldRow, type FieldSpecInfo } from "../api";
import { Badge, EmptyState, ErrorNote, Info, Loading, PageHeader, RunBadge } from "../components";
import { formatDateTime, formatValue, GROUP_LABELS, methodLabel, SEVERITY_LABELS, SEVERITY_ORDER } from "../format";
import { useLoad } from "../hooks";
import Calculations from "./Calculations";
import Review from "./Review";
import Reading from "../workbench/Reading";
import Compare from "../workbench/Compare";
import RedFlags from "../workbench/RedFlags";
import SelfCheck from "../workbench/SelfCheck";

const tabs = {
  review: "Review & sign-off",
  flags: "Red flags",
  calculations: "Calculations",
  facts: "Facts",
  exceptions: "Exceptions",
  coverage: "Checks & coverage",
  compare: "Compare",
};
// One line under the tabs, so nobody has to guess what a tab is for.
const TAB_HELP: Record<keyof typeof tabs, string> = {
  review: "Work through the flagged items, confirm the policy rules, then send the draft for approval.",
  flags: "What an appraiser would question, each with its pages and a question for management.",
  calculations: "Every ratio and total, worked out by code from cited facts. A figure built on a doubtful input stays blocked.",
  facts: "Everything read from the documents, each with the page it came from. Open Sources to compare readings.",
  exceptions: "Every problem the checks found, most serious first.",
  coverage: "Whether the figures read add up, and how many of the fields the IPO working needs were found.",
  compare: "What changed since the documents were first read, or against another run, with pages.",
};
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

  // Group the rows the way the IPO working reads: issuer first, policy last.
  const order = Object.keys(GROUP_LABELS);
  const groups = new Map<string, FieldRow[]>();
  for (const f of rows) {
    const g = specs.get(f.field_key)?.group ?? "other";
    groups.set(g, [...(groups.get(g) ?? []), f]);
  }
  const grouped = [...groups.entries()].sort(
    ([a], [b]) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99),
  );

  return (
    <>
      <div className="facts-toolbar">
        <label className="facts-search">
          <Search size={16} aria-hidden="true" />
          <span className="visually-hidden">Search</span>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search a field or value" />
        </label>
        <label className="facts-group">
          <span className="visually-hidden">Group</span>
          <select value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="all">All sections</option>
            {Object.entries(GROUP_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className={`facts-toggle${onlyReview ? " on" : ""}`}>
          <input type="checkbox" checked={onlyReview} onChange={(e) => setOnlyReview(e.target.checked)} />
          Needs review only
        </label>
        <span className="facts-count">{rows.length} of {fields.data.length} facts</span>
      </div>
      <div className="table-wrap" role="region" aria-label="Extracted facts" tabIndex={0}>
        <table className="table facts-table">
          <colgroup>
            <col style={{ width: "28%" }} />
            <col style={{ width: "27%" }} />
            <col style={{ width: "9%" }} />
            <col style={{ width: "18%" }} />
            <col style={{ width: "10%" }} />
            <col style={{ width: "128px" }} />
          </colgroup>
          <thead>
            <tr>
              <th>Field</th>
              <th>Value</th>
              <th>Period</th>
              <th>Source</th>
              <th>Status</th>
              <th aria-label="Compare" />
            </tr>
          </thead>
          {grouped.map(([g, list]) => (
            <tbody key={g}>
              {group === "all" && (
                <tr className="group-row">
                  <th colSpan={6} scope="rowgroup">
                    {GROUP_LABELS[g] ?? "Other"} <span>{list.length}</span>
                  </th>
                </tr>
              )}
              {list.map((f) => {
                const spec = specs.get(f.field_key);
                const link = sourceLink(f);
                return (
                  <FactRow key={f.id} open={open === f.id} onToggle={() => setOpen(open === f.id ? null : f.id)} colSpan={5}
                    detail={<Sources fieldId={f.id} names={names} specLabel={spec?.label ?? f.field_key} />}>
                    <td>
                      <strong title={f.field_key}>{spec?.label ?? f.field_key}</strong>
                      {f.entity && <div className="fact-entity">{f.entity}</div>}
                    </td>
                    <td>
                      <span className="fact-value" title={formatValue(f)}>
                        {formatValue(f)}
                      </span>
                    </td>
                    <td className="muted">{f.period ?? "–"}</td>
                    <td>
                      {link ? (
                        <Link to={link} className="fact-source">
                          {names.get(f.document_id ?? "") ?? "document"} <span>p.{f.page_number}</span>
                        </Link>
                      ) : (
                        "–"
                      )}
                    </td>
                    <td>
                      <StatusBadge status={f.validation_status} />
                    </td>
                  </FactRow>
                );
              })}
            </tbody>
          ))}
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
        <td className="fact-action">
          <button className="btn btn-small btn-ghost" onClick={onToggle} aria-expanded={open}>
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

function ExceptionItem({ e }: { e: ExceptionRow }) {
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
  const done = e.status !== "open";
  return (
    <li
      className={`exc-row sev-${e.severity}${done ? " done" : ""}`}
      title={[e.kind.replace(/_/g, " "), e.field_key].filter(Boolean).join(" · ")}
    >
      <span className="exc-dot" aria-hidden="true" />
      <div className="exc-main">
        <h3>{e.title}</h3>
        <p>{e.detail}</p>
        {error && <ErrorNote message={error} />}
      </div>
      <Badge tone={done ? "neutral" : tone}>{SEVERITY_LABELS[e.severity]}</Badge>
      <span className={`exc-status ${e.status}`}>{done ? (e.status === "waived" ? "Waived" : "Resolved") : "Open"}</span>
      {e.evidence_ids.length > 0 ? (
        <button className="btn btn-small btn-ghost" onClick={open}>
          Open source →
        </button>
      ) : (
        <span />
      )}
    </li>
  );
}

function Exceptions({ runId }: { runId: string }) {
  const exceptions = useLoad(() => factsApi.exceptions(runId), [runId]);
  if (exceptions.error) return <ErrorNote message={exceptions.error} onRetry={exceptions.reload} />;
  if (!exceptions.data) return <Loading what="exceptions" />;
  if (exceptions.data.length === 0)
    return <EmptyState title="No exceptions">Every check passed and every mandatory fact was found.</EmptyState>;
  // Open first, then the most serious.
  const sorted = [...exceptions.data].sort(
    (a, b) =>
      Number(a.status !== "open") - Number(b.status !== "open") ||
      (SEVERITY_ORDER[a.severity] ?? 9) - (SEVERITY_ORDER[b.severity] ?? 9),
  );
  const open = sorted.filter((e) => e.status === "open").length;
  return (
    <>
      <p className="exc-summary">
        <strong>{open}</strong> open · <strong>{sorted.length - open}</strong> resolved or waived
      </p>
      <ul className="exc-list">
        {sorted.map((e) => (
          <ExceptionItem key={e.id} e={e} />
        ))}
      </ul>
    </>
  );
}

function CoverageTab({ runId }: { runId: string }) {
  const coverage = useLoad(() => factsApi.coverage(runId), [runId]);
  if (coverage.error) return <ErrorNote message={coverage.error} onRetry={coverage.reload} />;
  if (!coverage.data) return <Loading what="coverage" />;
  const c = coverage.data;
  const pct = c.mandatory_total ? Math.round((c.mandatory_found / c.mandatory_total) * 100) : 0;
  return (
    <section className="card coverage-card" aria-label="Coverage">
      <div className="coverage-head">
        <div className="coverage-ring" style={{ "--pct": pct } as React.CSSProperties} aria-hidden="true">
          <span>{pct}%</span>
        </div>
        <p>
          <strong>
            {c.mandatory_found} of {c.mandatory_total}
          </strong>{" "}
          mandatory fields have an agreed value.
        </p>
      </div>
      <ul className="bars coverage-bars">
        {c.by_group.map((g) => {
          const full = g.total > 0 && g.found === g.total;
          return (
            <li key={g.group} className={full ? "full" : undefined}>
              <span>{GROUP_LABELS[g.group] ?? g.group}</span>
              <progress value={g.found} max={g.total} aria-label={`${g.group} coverage`} />
              <span className="small">
                {g.found}/{g.total} {full && <span className="cov-check" aria-label="complete">✓</span>}
              </span>
            </li>
          );
        })}
      </ul>
      {c.missing.length > 0 && (
        <div className="note note-bad">
          <div>
            <strong>Missing mandatory fields</strong>
            <ul>
              {c.missing.map((m) => (
                <li key={m.key} title={m.key}>
                  {m.label}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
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
  // The issuer's name makes a better title than a run id.
  const name = useLoad(() => factsApi.field(runId, "issuer.name").catch(() => []), [runId]);
  const rawIssuer = name.data?.[0]?.value_text ?? null;
  // Offer documents print the name in capitals; a title reads better in title case.
  const issuer =
    rawIssuer && rawIssuer === rawIssuer.toUpperCase()
      ? rawIssuer.toLowerCase().replace(/\b([a-z])/g, (m) => m.toUpperCase())
      : rawIssuer;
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
        title={issuer ?? `Run ${r.id.slice(0, 8)}`}
        subtitle={
          <>
            {r.document_ids.length} {r.document_ids.length === 1 ? "document" : "documents"} ·{" "}
            {formatDateTime(r.created_at)}
            {r.manifest?.review_required && (
              <span className="draft-chip" title="Draft rules require authorised validation. Nothing here is an approval.">
                Draft · not an approval
              </span>
            )}
          </>
        }
        actions={
          settled && (
            <details className="dl-menu">
              <summary className="btn btn-primary">
                <Download size={16} /> Download
              </summary>
              <div className="dl-list" role="group" aria-label="Download drafts">
              <a
                className="dl-item"
                href={api.exportUrl(r.id, "ipo-working")}
                aria-label="IPO Working (XLSX)"
                download
              >
                <FileSpreadsheet size={16} />
                IPO Working
              </a>
              <a
                className="dl-item"
                href={api.exportUrl(r.id, "ic-note")}
                aria-label="Draft IC Note (DOCX)"
                download
              >
                <FileText size={16} />
                Draft IC Note
              </a>
              {!demo && (
                <a
                  className="dl-item"
                  href={api.exportUrl(r.id, "ic-note-pdf")}
                  aria-label="Draft IC Note (PDF)"
                  download
                >
                  <FileText size={16} />
                  IC Note PDF
                </a>
              )}
              <a
                className="dl-item"
                href={api.exportUrl(r.id, "exceptions-compliance")}
                aria-label="Exceptions and compliance (XLSX)"
                download
              >
                <ListChecks size={16} />
                Exceptions
              </a>
              <a
                className="dl-item"
                href={api.exportUrl(r.id, "audit")}
                aria-label="Audit package (ZIP)"
                download
              >
                <Download size={16} />
                Audit package
              </a>
              </div>
            </details>
          )
        }
      />
      {r.status === "running" || r.status === "created" ? (
        <Reading run={r} />
      ) : (
        <>
          <section className="tiles run-totals" aria-label="Run summary">
            <div className="tile">
              <span className="tile-value">{coverage.data?.canonical ?? "-"}</span>
              <span className="tile-label">
                Facts <Info text={`Read from the documents, each with its page (${coverage.data?.candidates ?? "-"} readings in all).`} />
              </span>
            </div>
            <div className={`tile ${blocking ? "tile-bad" : "tile-good"}`}>
              <span className="tile-value">{coverage.data ? blocking : "–"}</span>
              <span className="tile-label">
                Serious exceptions <Info text="Problems that must be resolved before the draft can be submitted." />
              </span>
            </div>
            <div className={`tile ${coverage.data?.needing_review ? "tile-warn" : ""}`}>
              <span className="tile-value">{coverage.data?.needing_review ?? "-"}</span>
              <span className="tile-label">
                Need review <Info text="Facts read with less certainty. Worth a glance in the Facts tab." />
              </span>
            </div>
            <div className="tile">
              <span className="tile-value">
                {coverage.data ? `${coverage.data.mandatory_found}/${coverage.data.mandatory_total}` : "-"}
              </span>
              <span className="tile-label">
                Mandatory fields <Info text="Fields the IPO working must have, found in the documents." />
              </span>
            </div>
          </section>
          {coverage.error && <ErrorNote message={coverage.error} onRetry={coverage.reload} />}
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
              if ((t === "calculations" || t === "review" || t === "compare") && !settled) return null;
              return (
                <button
                  key={t}
                  role="tab"
                  tabIndex={activeTab === t ? 0 : -1}
                  aria-selected={activeTab === t}
                  className={activeTab === t ? "tab active" : "tab"}
                  title={TAB_HELP[t]}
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
          {activeTab === "coverage" && (
            <>
              <SelfCheck key={`check-${r.id}`} runId={r.id} />
              <CoverageTab runId={r.id} />
            </>
          )}
          {activeTab === "calculations" && <Calculations key={r.id} runId={r.id} />}
          {activeTab === "compare" && <Compare key={r.id} runId={r.id} />}
          {activeTab === "flags" && <RedFlags key={r.id} runId={r.id} />}
        </>
      )}
    </>
  );
}
