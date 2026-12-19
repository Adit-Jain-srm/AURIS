import { useContext, useState } from "react";
import { useIdentity } from "../Session";
import { demo, factsApi, type MetricRead } from "../api";
import { Badge, ErrorNote, Loading } from "../components";
import { useLoad, WorkspaceVersion } from "../hooks";

const labels: Record<string, string> = {
  "anchor.largest_allocation_pct": "Largest investor’s share of anchor allocation",
  "anchor.allocation_crore": "Total anchor allocation",
  "holding.free_float_pct": "Post-issue free float",
  "holding.bank_post_issue_pct": "Proposed bank holding",
  "capital.post_issue_shares": "Post-issue shares",
  "financial.debt_to_equity": "Debt to equity",
  "exposure.headroom_internal_pct": "Internal limit headroom (points of net worth)",
  "exposure.headroom_regulatory_pct": "Regulatory limit headroom (points of net worth)",
  "exposure.headroom_internal_crore": "Internal limit headroom",
  "exposure.headroom_regulatory_crore": "Regulatory limit headroom",
  "financial.ebitda_margin": "EBITDA margin",
  "financial.pat_growth": "PAT growth",
  "financial.pat_margin_total_income": "PAT margin on total income",
  "financial.revenue_growth": "Revenue growth",
  "financial.roe_average_equity": "Return on average equity",
  "valuation.pe_cap_diluted": "Diluted P/E at cap",
  "valuation.pe_floor_diluted": "Diluted P/E at floor",
  "valuation.post_issue_market_cap_cap": "Post-issue market capitalisation at cap",
  "valuation.post_issue_market_cap_floor": "Post-issue market capitalisation at floor",
};

function result(metric: MetricRead): string {
  const value = metric.exact_value ?? metric.value;
  if (metric.status !== "computed" || value == null) return "—";
  // Keep the original decimal string, including trailing zeroes.
  switch (metric.unit) {
    case "percent": return `${value}%`;
    case "times": return `${value}×`;
    case "INR_crore": return `₹ ${value} crore`;
    default: return [value, metric.unit].filter(Boolean).join(" ");
  }
}

// Warning codes from the engine, in plain words for a reviewer.
const warningText: Record<string, string> = {
  default_period_selected:
    "Years chosen by the default rule: the latest full financial year (growth compares it with the year before).",
  negative_revenue: "Revenue is negative.",
  negative_total_income: "Total income is negative.",
  limit_exceeded: "The exposure already exceeds this limit, so the headroom is negative.",
};

function notes(metric: MetricRead): string {
  const issues = metric.validation_issues.map((issue) => issue.detail).filter(Boolean);
  if (!issues.length && metric.blocked_reason) issues.push(metric.blocked_reason.replaceAll("_", " "));
  // The default-years note only matters for a number that was actually produced.
  const warnings = metric.warnings
    .filter((code) => code !== "default_period_selected" || metric.status === "computed")
    .map((code) => warningText[code] ?? code.replaceAll("_", " "));
  return [...issues, ...warnings].join(" ");
}

export default function Calculations({ runId }: { runId: string }) {
  const saved = useLoad(() => factsApi.metrics(runId), [runId]);
  const version = useContext(WorkspaceVersion);
  const [results, setResults] = useState<{ version: string; rows: MetricRead[] } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const identity = useIdentity();

  async function calculate() {
    setPending(true);
    setError(null);
    try {
      setResults({ version, rows: await factsApi.calculate(runId) });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
    }
  }

  if (saved.error) return <ErrorNote message={saved.error} onRetry={saved.reload} />;
  if (!saved.data) return <Loading what="calculations" />;
  const rows = (results?.version === version ? results.rows : saved.data).filter((m) => m.status !== "stale" && m.freshness_status !== "stale");
  const blocked = rows.filter((m) => m.status === "blocked").length;

  return (
    <>
      <div className="toolbar">
        {!demo && identity?.role !== "reviewer" && (
          <button className="btn btn-primary" disabled={pending} onClick={calculate}>
            {pending ? "Calculating…" : rows.length ? "Recalculate metrics" : "Calculate metrics"}
          </button>
        )}
        <span className="muted" role="status">
          {rows.length
            ? `${rows.length - blocked} computed · ${blocked} blocked · Saved for draft reports`
            : "Calculate this run’s metrics to include them in the draft reports."}
        </span>
      </div>
      {error && <ErrorNote message={error} />}
      {rows.length > 0 && (
        <div className="table-wrap" role="region" aria-label="Metric results" tabIndex={0}>
          <table className="table facts" aria-label="Financial calculations">
            <thead>
              <tr><th>Metric and formula</th><th>Value</th><th>Status</th><th>Checks and warnings</th></tr>
            </thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.id}>
                  <td>
                    <strong>{labels[m.metric_key] ?? m.metric_key}</strong>
                    <div className="small muted"><code>{m.formula}</code>{m.revision && ` · Rev ${m.revision}`}</div>
                  </td>
                  <td className="num">{result(m)}</td>
                  <td>{m.status === "computed" ? <Badge tone="good">Computed</Badge> : <Badge tone="warn">Blocked</Badge>}</td>
                  <td>{notes(m) || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
