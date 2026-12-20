import { useContext, useState } from "react";
import { useIdentity } from "../Session";
import { demo, factsApi, type MetricRead } from "../api";
import { Badge, ErrorNote, Loading } from "../components";
import { useLoad, WorkspaceVersion } from "../hooks";
import WhatIf from "../workbench/WhatIf";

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
    case "INR_crore": {
      // Group the whole rupees the Indian way, keeping the exact decimals.
      const [whole = "", frac] = value.split(".");
      const grouped = /^-?\d+$/.test(whole) ? Number(whole).toLocaleString("en-IN") : whole;
      return `₹${grouped}${frac !== undefined ? "." + frac : ""} crore`;
    }
    case "shares":
      // Share counts read better with Indian grouping (50,00,000).
      return /^\d+$/.test(value) ? `${Number(value).toLocaleString("en-IN")} shares` : `${value} shares`;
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

const DEFAULT_YEARS = "default_period_selected";

// Metrics in the order an IPO note reads them.
const GROUPS: { title: string; prefixes: string[] }[] = [
  { title: "Valuation", prefixes: ["valuation."] },
  { title: "Anchor book", prefixes: ["anchor."] },
  { title: "Financial performance", prefixes: ["financial."] },
  { title: "Shares and holding", prefixes: ["capital.", "holding."] },
  { title: "Bank exposure limits", prefixes: ["exposure."] },
];

function pretty(key: string, names: Map<string, string>): string {
  return names.get(key) ?? key.split(".").pop()!.replaceAll("_", " ");
}

/** One short note per metric: what blocks it, by name, or what to keep in mind. */
function notes(metric: MetricRead, names: Map<string, string>): string {
  const missing = new Set<string>();
  const other = new Set<string>();
  for (const issue of metric.validation_issues) {
    const key = issue.field_key ?? (issue.reason === "missing_input" ? issue.expected_value : null);
    if (issue.reason === "missing_input" && key) missing.add(pretty(key, names));
    else if (issue.reason === "invalid_fact") other.add("Waits for a reviewed input. Resolve the flagged item in Review.");
    else if (issue.detail) other.add(issue.detail);
  }
  if (!missing.size && !other.size && metric.blocked_reason)
    other.add(
      metric.blocked_reason === "invalid_fact"
        ? "Waits for a reviewed input. Resolve the flagged item in Review."
        : metric.blocked_reason.replaceAll("_", " "),
    );
  const parts = [...other];
  if (missing.size) {
    const bank = metric.metric_key.startsWith("holding.bank_");
    parts.unshift(`Missing: ${[...missing].join(", ")}${bank ? " (the bank's own figures, not in the offer documents)" : ""}.`);
  }
  for (const code of metric.warnings)
    if (code !== DEFAULT_YEARS) parts.push(warningText[code] ?? code.replaceAll("_", " "));
  return parts.join(" ");
}

export default function Calculations({ runId }: { runId: string }) {
  const saved = useLoad(() => factsApi.metrics(runId), [runId]);
  const catalog = useLoad(() => factsApi.catalog().catch(() => []), []);
  const names = new Map((catalog.data ?? []).map((f) => [f.key, f.label]));
  const version = useContext(WorkspaceVersion);
  // Fresh results, and the saved list they were computed over. They stay on screen until a newer
  // saved list arrives, so a live update right after recalculating never flashes the old numbers.
  const [results, setResults] = useState<{ version: string; basis: MetricRead[] | null; rows: MetricRead[] } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const identity = useIdentity();

  async function calculate() {
    setPending(true);
    setError(null);
    try {
      const rows = await factsApi.calculate(runId);
      setResults({ version, basis: saved.data, rows });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
    }
  }

  if (saved.error) return <ErrorNote message={saved.error} onRetry={saved.reload} />;
  if (!saved.data) return <Loading what="calculations" />;
  const current = results && (results.version === version || results.basis === saved.data) ? results.rows : saved.data;
  // The server may return metrics in any order; a fixed order keeps rows from jumping on recalculation.
  const order = Object.keys(labels);
  const rank = (key: string) => (order.indexOf(key) + 1 || order.length + 1);
  const rows = current
    .filter((m) => m.status !== "stale" && m.freshness_status !== "stale")
    .sort((a, b) => rank(a.metric_key) - rank(b.metric_key) || a.metric_key.localeCompare(b.metric_key));
  const blocked = rows.filter((m) => m.status === "blocked").length;
  const latestYear = (m: MetricRead) => m.status === "computed" && m.warnings.includes(DEFAULT_YEARS);
  const anyLatestYear = rows.some(latestYear);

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
            ? `${rows.length - blocked} computed · ${blocked} waiting for input · saved for the drafts`
            : "Calculate this run’s metrics to include them in the draft reports."}
        </span>
      </div>
      {error && <ErrorNote message={error} />}
      {anyLatestYear && (
        <p className="calc-footnote small muted">
          <span className="fy-chip">Latest FY</span> {warningText[DEFAULT_YEARS]}
        </p>
      )}
      <WhatIf runId={runId} />
      {rows.length > 0 && (
        <div className="table-wrap" role="region" aria-label="Metric results" tabIndex={0}>
          <table className="table facts calc-table" aria-label="Financial calculations">
            <thead>
              <tr>
                <th>Metric</th>
                <th className="num">Value</th>
                <th>Status</th>
                <th>Notes</th>
              </tr>
            </thead>
            {[...GROUPS, { title: "Other", prefixes: [] }].map((group, _i, all) => {
              const mine = rows.filter((m) =>
                group.prefixes.length
                  ? group.prefixes.some((p) => m.metric_key.startsWith(p))
                  : !all.some((g) => g.prefixes.some((p) => m.metric_key.startsWith(p))),
              );
              if (!mine.length) return null;
              return (
                <tbody key={group.title}>
                  <tr className="group-row">
                    <th colSpan={4} scope="rowgroup">
                      {group.title}
                    </th>
                  </tr>
                  {mine.map((m) => {
                    const done = m.status === "computed";
                    return (
                      <tr key={m.id} className={done ? undefined : "blocked-row"}>
                        <td>
                          <strong title={`${m.formula}${m.revision ? ` · revision ${m.revision}` : ""}`}>
                            {labels[m.metric_key] ?? m.metric_key}
                          </strong>
                        </td>
                        <td className="num calc-value">{result(m)}</td>
                        <td>{done ? <Badge tone="good">Computed</Badge> : <Badge tone="warn">Blocked</Badge>}</td>
                        <td className="calc-note">
                          {latestYear(m) && <span className="fy-chip">Latest FY</span>} {notes(m, names)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              );
            })}
          </table>
        </div>
      )}
    </>
  );
}
