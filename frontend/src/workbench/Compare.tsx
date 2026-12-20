import { useState } from "react";
import { Link } from "react-router-dom";
import { api, factsApi, type CompareFact, type CompareSide } from "../api";
import { Badge, EmptyState, ErrorNote, Loading } from "../components";
import { formatDateTime, formatValue } from "../format";
import { useLoad } from "../hooks";
import { METRIC_LABELS } from "../metricLabels";
import "./compare.css";

const LIMIT = 80;

function show(side: CompareSide | null): string {
  if (!side) return "—";
  const decimal = /^-?\d+(\.\d+)?$/.test(side.value) ? side.value : null;
  return formatValue({ value_decimal: decimal, value_text: side.value, normalized_unit: side.unit, validation_status: "valid" });
}

function metric(value: string | null, unit: string | null): string {
  if (value == null) return "Blocked";
  if (unit === "percent") return `${value}%`;
  if (unit === "times") return `${value}×`;
  if (unit === "INR_crore") return `₹${value} crore`;
  return value;
}

function Source({ side }: { side: CompareSide | null }) {
  if (!side?.document_id || !side.page) return <span className="muted">—</span>;
  const evidence = side.evidence_id ? `&evidence=${side.evidence_id}` : "";
  return (
    <Link to={`/documents/${side.document_id}?page=${side.page}${evidence}`} title={side.filename ?? undefined}>
      {side.filename ?? "source"} · p.{side.page}
    </Link>
  );
}

function Row({ fact, kind }: { fact: CompareFact; kind: "changed" | "added" | "removed" }) {
  const scope = [fact.entity, fact.period].filter(Boolean).join(" · ");
  return (
    <tr>
      <td>
        <strong>{fact.label}</strong>
        {scope && <span className="muted small compare-scope">{scope}</span>}
      </td>
      <td className="compare-before">{kind === "added" ? <Badge tone="good">New</Badge> : show(fact.before)}</td>
      <td className="compare-after">{kind === "removed" ? <Badge tone="neutral">Gone</Badge> : <strong>{show(fact.after)}</strong>}</td>
      <td className="compare-source"><Source side={fact.after ?? fact.before} /></td>
    </tr>
  );
}

/** What changed: since this run was first read (reviewer corrections), or against another run. */
export default function Compare({ runId }: { runId: string }) {
  const [base, setBase] = useState("");
  const runs = useLoad(() => api.runs().catch(() => []), []);
  const diff = useLoad(() => factsApi.compare(runId, base || undefined), [runId, base]);
  const others = (runs.data ?? []).filter((r) => r.id !== runId);

  const facts = diff.data
    ? [
        ...diff.data.changed.map((f) => ({ f, kind: "changed" as const })),
        ...diff.data.added.map((f) => ({ f, kind: "added" as const })),
        ...diff.data.removed.map((f) => ({ f, kind: "removed" as const })),
      ]
    : [];
  const d = diff.data;
  const nothing = d && !facts.length && !d.metrics.length;

  return (
    <section className="card compare-card" aria-label="What changed">
      <div className="compare-head">
        <div>
          <h3>What changed</h3>
          <p className="muted small">Every difference, with the page it came from. Nothing here changes the run.</p>
        </div>
        <label className="compare-pick">
          <span className="small muted">Compare with</span>
          <select value={base} onChange={(e) => setBase(e.target.value)} aria-label="Compare with">
            <option value="">As first read, before review</option>
            {others.map((r) => (
              <option key={r.id} value={r.id}>
                Run {r.id.slice(0, 8)} · {formatDateTime(r.created_at)} · {r.document_ids.length} docs
              </option>
            ))}
          </select>
        </label>
      </div>

      {diff.error && <ErrorNote message={diff.error} onRetry={diff.reload} />}
      {!d && !diff.error && <Loading what="changes" />}
      {d && (
        <ul className="compare-chips" aria-label="Summary">
          <li><strong>{d.changed.length}</strong> changed</li>
          <li><strong>{d.added.length}</strong> new</li>
          <li><strong>{d.removed.length}</strong> gone</li>
          <li><strong>{d.metrics.length}</strong> calculations moved</li>
          <li className="muted"><strong>{d.unchanged}</strong> unchanged</li>
        </ul>
      )}
      {nothing && (
        <EmptyState title="No changes">
          {base
            ? "Same facts and the same calculations as that run."
            : "Nothing has been corrected since the documents were read. Correct a value in Review and it shows up here with its effect."}
        </EmptyState>
      )}

      {facts.length > 0 && (
        <div className="table-wrap" role="region" aria-label="Changed facts" tabIndex={0}>
          <table className="table compare-table" aria-label="Changed facts">
            <colgroup><col className="c-field" /><col /><col /><col className="c-source" /></colgroup>
            <thead>
              <tr><th>Fact</th><th>Before</th><th>Now</th><th>Source</th></tr>
            </thead>
            <tbody>
              {facts.slice(0, LIMIT).map(({ f, kind }, i) => <Row key={`${kind}-${f.field_key}-${i}`} fact={f} kind={kind} />)}
            </tbody>
          </table>
          {facts.length > LIMIT && <p className="muted small compare-more">and {facts.length - LIMIT} more</p>}
        </div>
      )}

      {d && d.metrics.length > 0 && (
        <div className="table-wrap" role="region" aria-label="Changed calculations" tabIndex={0}>
          <table className="table compare-table" aria-label="Changed calculations">
            <colgroup><col className="c-field" /><col /><col /><col className="c-source" /></colgroup>
            <thead>
              <tr><th>Calculation</th><th>Before</th><th>Now</th><th /></tr>
            </thead>
            <tbody>
              {d.metrics.map((m) => (
                <tr key={m.metric_key}>
                  <td><strong>{METRIC_LABELS[m.metric_key] ?? m.metric_key}</strong></td>
                  <td className="compare-before">{metric(m.before, m.unit)}</td>
                  <td className="compare-after"><strong>{metric(m.after, m.unit)}</strong></td>
                  <td className="muted small">worked out by code</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
