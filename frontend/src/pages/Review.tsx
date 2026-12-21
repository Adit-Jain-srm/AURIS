import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useReviewDraft } from "../useReviewDraft";
import PageWindow from "../workbench/PageWindow";
import {
  api,
  factsApi,
  demo,
  reviewApi,
  type Comparison,
  type DecisionResult,
  type FieldRow,
  type FieldSpecInfo,
  type GateCategory,
  type LineageNode,
  type NarrativeSectionRow,
  type PolicyOutcome,
  type QueueItem,
  type RunRead,
} from "../api";
import { Badge, EmptyState, ErrorNote, Loading } from "../components";
import { formatDateTime, formatValue, SEVERITY_LABELS } from "../format";
import { useIdentity } from "../Session";
import { useLoad } from "../hooks";

export const GATE_LABELS: Record<GateCategory, string> = {
  missing_evidence: "Missing evidence",
  material_conflict: "Material conflict",
  stale_data: "Stale data",
  uncertain_policy: "Uncertain policy outcome",
  blocking_exception: "Blocking exception",
};

// What each label means for the person doing the work.
const SEVERITY_HELP: Record<string, string> = {
  blocking: "Stops submission until it is fixed",
  critical: "Needs your decision",
  conditional: "Allowed, with a condition to note",
  informational: "For information, no action needed",
};
const GATE_HELP: Record<GateCategory, string> = {
  missing_evidence: "a required fact has no source",
  material_conflict: "two sources disagree",
  stale_data: "the source may be out of date",
  uncertain_policy: "a policy rule needs a person to decide",
  blocking_exception: "a check failed",
};

// How a reading was taken, in words a reviewer uses.
const METHOD_LABELS: Record<string, string> = {
  native_text: "Text layer",
  ocr: "Scanned page (OCR)",
  table: "Table",
  vision: "Vision model",
  manual: "Entered by a person",
  reviewer: "Entered by a person",
};
const STATUS_LABELS: Record<string, { text: string; tone: "good" | "warn" | "neutral" | "bad" }> = {
  valid: { text: "Agrees with checks", tone: "good" },
  needs_review: { text: "Needs review", tone: "warn" },
  superseded: { text: "Replaced", tone: "neutral" },
  placeholder: { text: "Blank", tone: "neutral" },
  invalid: { text: "Fails checks", tone: "bad" },
};

/** Just the digits, so "₹ 150" and "150" count as the same printing. */
const digits = (text: string) => text.replace(/[^\d.]/g, "").replace(/^0+(?=\d)/, "");

function StepHead({ n, title, children }: { n: number; title: string; children?: React.ReactNode }) {
  return (
    <header className="step-head">
      <span className="step-no" aria-hidden="true">{n}</span>
      <div>
        <h2>
          <span className="visually-hidden">Step {n}: </span>
          {title}
        </h2>
        {children && <p>{children}</p>}
      </div>
    </header>
  );
}

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function severityTone(severity: string): "bad" | "warn" | "neutral" {
  return severity === "blocking" || severity === "critical" ? "bad" : severity === "conditional" ? "warn" : "neutral";
}

function Rationale({ value, onChange, label = "Rationale (required)", disabled = false }: {
  value: string; onChange: (v: string) => void; label?: string; disabled?: boolean;
}) {
  return (
    <label className="stack">
      {label}
      <textarea disabled={disabled} value={value} onChange={(e) => onChange(e.target.value)} rows={2} aria-required="true" placeholder="Why? This is recorded in the audit trail." />
    </label>
  );
}

function Outcome({ result }: { result: DecisionResult }) {
  const effects = result.propagation?.effects;
  return (
    <div className={`note ${result.verification && result.verification.status !== "valid" ? "note-warn" : "note-good"}`} role="status">
      <div>
        <strong>Recorded.</strong> {result.event.action} by {result.event.actor} at {formatDateTime(result.event.created_at)}.
        {result.verification && result.verification.status !== "valid" && (
          <p>
            Re-verification did not pass, so the fact stays under review and the exception stays open:{" "}
            {result.verification.issues.join("; ")}
          </p>
        )}
        {effects && (
          <p className="small">
            Recomputed: {effects.metrics?.changed.length ?? 0} metric(s), {effects.policies?.changed.length ?? 0} policy
            rule(s), {effects.sections?.changed.length ?? 0} report section(s).
            {(effects.sign_offs_invalidated?.length ?? 0) > 0 && " Existing sign-off was invalidated."}
          </p>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ comparison and decision

function focusComparison(panel: HTMLElement | null) {
  panel?.focus({ preventScroll: true });
  panel?.scrollIntoView?.({ block: "start", behavior: "instant" });
}

function ComparisonPanel({
  run,
  item,
  actor,
  specs,
  onDecided,
  onReturn,
  panel,
}: {
  run: RunRead;
  item: QueueItem;
  actor: string;
  specs: Map<string, FieldSpecInfo>;
  onDecided: (result: DecisionResult) => void;
  onReturn: () => void;
  panel: React.RefObject<HTMLElement | null>;
}) {
  const identity = useIdentity();
  const exercise = identity?.evaluation;
  const e = item.exception;
  const runId = run.id;
  const slides = new Set(run.manifest?.documents.filter(d => /\.pptx$/i.test(d.filename)).map(d => d.document_id));
  const comparison = useLoad(() => reviewApi.compare(runId, e.id), [runId, e.id]);
  const ruleId = (e.details?.rule_id as string | undefined) ?? null;
  const { draft, update } = useReviewDraft(item, actor, comparison.data);
  const { action, value, unit, period, targetId, query, matches, evidenceId, candidateId, outcome, rationale, busy } = draft;
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = useRef(false);
  const ready = !!comparison.data;
  useEffect(() => {
    active.current = true;
    // Arrow-key navigation should keep focus on the selected tab.
    if (ready && !document.activeElement?.matches('[role="tab"]')) focusComparison(panel.current);
    return () => { active.current = false; };
  }, [ready, panel]);

  if (comparison.error) return <ErrorNote message={comparison.error} onRetry={comparison.reload} />;
  if (!comparison.data) return <Loading what="evidence comparison" />;
  const c: Comparison = comparison.data;
  const current = c.current.length === 1 ? c.current[0] : c.current.find(row => row.id === targetId);
  const candidates = c.candidates.filter(row => row.field_key === e.field_key && (!current ||
    (row.period === current.period && row.entity === current.entity && row.accounting_basis === current.accounting_basis)));
  const regions = [...new Map([...c.evidence, ...(matches ?? [])].map(region => [region.id, region])).values()];
  const spec = e.field_key ? specs.get(e.field_key) : undefined;
  const closed = e.status !== "open" || c.exception.status !== "open";

  async function search() {
    setSearching(true);
    setError(null);
    try {
      const results = await reviewApi.searchEvidence(runId, query.trim());
      if (active.current) update({ matches: results, evidenceId: "" });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSearching(false);
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    if (busy || searching) return;
    if (!actor.trim()) return setError("Sign in again to record a decision.");
    if (rationale.trim().length < 3) return setError("A rationale is required for every decision.");
    if ((action === "correct" || action === "confirm") && c.current.length > 1 && !current) {
      return setError("Choose the fact you are reviewing.");
    }
    update({ busy: true });
    try {
      let outcomeResult: DecisionResult;
      if (action === "determine" && ruleId) {
        outcomeResult = await reviewApi.determine(runId, ruleId, { actor, rationale, outcome });
      } else if (action === "waive") {
        outcomeResult = await reviewApi.waive(runId, e.id, { actor, rationale });
      } else if (action === "comment") {
        outcomeResult = await reviewApi.comment(runId, e.id, { actor, rationale });
      } else {
        outcomeResult = await reviewApi.decideFact(runId, {
          actor,
          rationale,
          action: action === "confirm" ? "confirm" : "correct",
          field_id: current?.id ?? null,
          field_key: current ? null : e.field_key,
          value: action === "correct" && !candidateId ? value : null,
          unit: action === "correct" && !candidateId && unit ? unit : null,
          candidate_id: action === "correct" && candidateId ? candidateId : null,
          evidence_id: action === "correct" && candidateId ? null : evidenceId || null,
          period: current || candidateId ? null : period || null,
          entity: !current && !candidateId && typeof e.details?.entity === "string" ? e.details.entity : null,
          exception_id: e.id,
        });
      }
      update(null);
      comparison.reload();
      onDecided(outcomeResult);
    } catch (err) {
      update({ busy: false });
      setError(errorText(err));
    }
  }

  const names = new Map((run.manifest?.documents ?? []).map((d) => [d.document_id, d.filename]));
  const showPeriod = [...c.history, ...c.candidates].some((row) => row.period);
  const fieldRow = (row: FieldRow, role: string) => {
    const st = STATUS_LABELS[row.validation_status] ?? { text: row.validation_status.replace("_", " "), tone: "neutral" as const };
    return (
      <tr key={row.id}>
        <td>
          <Badge tone={role === "Current" ? "info" : role === "Replaced" ? "neutral" : "good"}>
            {role === "Current" ? "In the draft" : role === "Reading" ? "In the document" : role}
          </Badge>
        </td>
        <td className="num">
          <strong>{formatValue(row)}</strong>
          {row.raw_value && digits(row.raw_value) !== digits(formatValue(row)) && (
            <div className="small muted">printed as “{row.raw_value}”</div>
          )}
        </td>
        {showPeriod && <td>{row.period ?? "-"}</td>}
        <td>
          {row.document_id && names.get(row.document_id) ? `${names.get(row.document_id)}, ` : ""}
          {row.page_number ? `page ${row.page_number}` : "-"}
        </td>
        <td>{METHOD_LABELS[row.method] ?? row.method.replace(/_/g, " ")}</td>
        <td>
          <Badge tone={st.tone}>{st.text}</Badge>
        </td>
      </tr>
    );
  };

  return (
    <section className="card review-compare" aria-label="Evidence comparison" tabIndex={-1} ref={panel}>
      <button type="button" className="link return-queue" onClick={onReturn}>← Back to queue</button>
      <div className="row-between">
        <h3>{e.title}</h3>
        <Badge tone={severityTone(e.severity)}>{SEVERITY_LABELS[e.severity]}</Badge>
      </div>
      <p className="compare-lead">{e.detail}</p>

      {c.policy_test && (
        <div className="rule-check">
          <div>
            <span>Rule</span>
            <strong>{c.policy_test.rule_id}</strong>
          </div>
          <div>
            <span>Requires</span>
            <strong>
              {c.policy_test.operator} {c.policy_test.threshold}
            </strong>
          </div>
          <div className="rule-found">
            <span>Found in the documents</span>
            {c.policy_test.actual_value ? (
              <ul>
                {String(c.policy_test.actual_value)
                  .split(/;\s*/)
                  .filter(Boolean)
                  .map((pair) => {
                    const [key = "", ...rest] = pair.split("=");
                    return (
                      <li key={pair}>
                        {specs.get(key.trim())?.label ?? key.trim()}: <strong>{rest.join("=") || "-"}</strong>
                      </li>
                    );
                  })}
              </ul>
            ) : (
              <strong>not available</strong>
            )}
          </div>
          <div>
            <span>System result</span>
            <strong>{c.policy_test.outcome.replace("_", " ")}</strong>
          </div>
        </div>
      )}

      {(c.history.length > 0 || c.candidates.length > 0) && (
        <div className="table-wrap" role="region" aria-label="Compare readings" tabIndex={0}>
          <table className="table">
            <thead>
              <tr>
                <th>Where</th>
                <th>Value</th>
                {showPeriod && <th>Period</th>}
                <th>Source</th>
                <th>Read from</th>
                <th>Check</th>
              </tr>
            </thead>
            <tbody>
              {c.history.map((row) => fieldRow(row, c.current.some((r) => r.id === row.id) ? "Current" : "Replaced"))}
              {c.candidates.map((row) => fieldRow(row, "Reading"))}
            </tbody>
          </table>
        </div>
      )}

      {regions.length > 0 && (
        <>
        <h4 className="evidence-title">Evidence from the documents</h4>
        <div className="evidence-strip" aria-label="Source regions">
          {regions.map((ev) => (
            <figure key={ev.id} className={evidenceId === ev.id ? "selected" : ""}>
              {!slides.has(ev.document_id) && <PageWindow evidence={ev} />}
              <figcaption className="small">
                <span className="ev-doc">
                  {names.get(ev.document_id) ?? "Document"} · page {ev.page_number}
                </span>
                <span className="ev-text">“{ev.text.length > 90 ? ev.text.slice(0, 90) + "…" : ev.text}”</span>
                <Link className="inspect-source"
                  to={`/documents/${ev.document_id}?page=${ev.page_number}&evidence=${encodeURIComponent(ev.id)}`}
                  aria-label={`Inspect source on page ${ev.page_number} · ${ev.id.slice(0, 11)}`}>
                  Open the page →
                </Link>
              </figcaption>
            </figure>
          ))}
        </div>
        </>
      )}

      {c.events.length > 0 && (
        <details>
          <summary>Audit trail ({c.events.length})</summary>
          <ul className="audit">
            {c.events.map((ev) => (
              <li key={ev.id}>
                <strong>{ev.action}</strong> by {ev.actor} · {formatDateTime(ev.created_at)} — {ev.rationale}
              </li>
            ))}
          </ul>
        </details>
      )}

      {demo ? (
        <p className="muted">Decisions are disabled in this read-only example.</p>
      ) : identity?.role === "reviewer" ? (
        <p className="muted">Check this evidence against the submitted draft, then record your decision in sign-off.</p>
      ) : exercise && !item.gate && !closed ? (
        <p className="muted">This notice is for information only. It does not block submission.</p>
      ) : closed ? (
        <p className="muted">This item is {e.status === "open" ? c.exception.status : e.status}. Its history is kept above.</p>
      ) : (
        <form className="review-form" onSubmit={submit}>
          <fieldset disabled={busy || searching}>
            <legend>Decision</legend>
            <div className="toolbar">
              {ruleId ? (
                <>
                  <label className="check">
                    <input type="radio" name="decision" checked={action === "determine"} onChange={() => update({ action: "determine" })} /> Record outcome
                  </label>
                  {!exercise && <label className="check">
                    <input type="radio" name="decision" checked={action === "waive"} onChange={() => update({ action: "waive" })} /> Defer (stays pending)
                  </label>}
                </>
              ) : (
                <>
                  {!exercise && c.current.length > 0 && (
                    <label className="check">
                      <input type="radio" name="decision" checked={action === "confirm"} onChange={() => update({ action: "confirm" })} /> Confirm current
                    </label>
                  )}
                  <label className="check">
                    <input type="radio" name="decision" checked={action === "correct"} onChange={() => update({ action: "correct" })} /> Correct
                  </label>
                  {!exercise && e.severity !== "blocking" && (
                    <label className="check">
                      <input type="radio" name="decision" checked={action === "waive"} onChange={() => update({ action: "waive" })} /> Waive
                    </label>
                  )}
                </>
              )}
              <label className="check">
                <input type="radio" name="decision" checked={action === "comment"} onChange={() => update({ action: "comment" })} /> Comment only
              </label>
            </div>

            {action === "determine" && (
              <label>
                Outcome
                <select value={outcome} onChange={(ev) => update({ outcome: ev.target.value as PolicyOutcome })}>
                  <option value="pass">Pass</option>
                  <option value="conditional">Conditional</option>
                  <option value="fail">Fail</option>
                </select>
              </label>
            )}

            {(action === "correct" || action === "confirm") && c.current.length > 1 && (
              <label>
                Fact to review
                <select value={current?.id ?? ""} onChange={(ev) => {
                  update({ targetId: ev.target.value, candidateId: "", evidenceId: "", value: "", unit: "", rationale: "" });
                }}>
                  <option value="">Choose a period and entity</option>
                  {c.current.map(row => (
                    <option key={row.id} value={row.id}>
                      {[row.period, row.entity, row.accounting_basis, row.raw_value, row.evidence_id].filter(Boolean).join(" · ")}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {action === "correct" && (
              <div className="toolbar">
                {candidates.length > 0 && (
                  <label>
                    Adopt a reading
                    <select value={candidateId} onChange={(ev) => update({ candidateId: ev.target.value, evidenceId: "" })}>
                      <option value="">{exercise ? "Choose the cited price" : "— type a value instead —"}</option>
                      {candidates.map((row) => (
                        <option key={row.id} value={row.id}>
                          {row.raw_value} ({row.period ?? "no period"}, p.{row.page_number ?? "?"})
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {!exercise && !candidateId && (
                  <>
                    <label>
                      Value
                      <input value={value} onChange={(ev) => update({ value: ev.target.value })} placeholder={spec?.unit ?? ""} />
                    </label>
                    <label>
                      Unit
                      <input value={unit} onChange={(ev) => update({ unit: ev.target.value })} placeholder={spec?.unit ?? "catalogue unit"} />
                    </label>
                  </>
                )}
                {spec && spec.periodic !== "none" && !current && !candidateId && (
                  <label>
                    Period
                    <input value={period} onChange={(ev) => update({ period: ev.target.value })} placeholder="FY2026" />
                  </label>
                )}
              </div>
            )}

            {!exercise && ((action === "correct" && !candidateId) || action === "confirm") && (
              <>
              <div className="toolbar">
                <label>
                  Find a source in this run
                  <input type="search" maxLength={160} value={query} onChange={ev => update({ query: ev.target.value })}
                    onKeyDown={ev => {
                      if (ev.key === "Enter") {
                        ev.preventDefault();
                        if (query.trim() && !searching) void search();
                      }
                    }} />
                </label>
                <button aria-busy={searching} className="btn" type="button" disabled={searching || !query.trim()} onClick={search}>
                  {searching ? "Searching…" : "Search evidence"}
                </button>
                {matches && <span role="status">{matches.length} matching regions{matches.length === 25 && " shown. Narrow your search for more."}</span>}
              </div>
              <label>
                Cite source region
                <select value={evidenceId} onChange={(ev) => update({ evidenceId: ev.target.value })}>
                  <option value="">{current?.evidence_id ? "keep the current citation" : "— choose evidence —"}</option>
                  {regions.map((ev) => (
                    <option key={ev.id} value={ev.id}>
                      p.{ev.page_number}: {ev.text.slice(0, 60)}
                    </option>
                  ))}
                </select>
              </label>
              </>
            )}

            <Rationale value={rationale} onChange={text => update({ rationale: text })} />
            <button aria-busy={busy} className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? "Recording…" : "Record decision"}
            </button>
          </fieldset>
        </form>
      )}
      {error && <ErrorNote message={error} />}
    </section>
  );
}

// ------------------------------------------------------------------ queue

function Queue({
  run,
  actor,
  specs,
  onChanged,
}: {
  run: RunRead;
  actor: string;
  specs: Map<string, FieldSpecInfo>;
  onChanged: () => void;
}) {
  const identity = useIdentity();
  const queue = useLoad(() => reviewApi.queue(run.id), [run.id]);
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "open";
  const severity = params.get("severity") ?? "all";
  const gate = params.get("gate") ?? "all";
  const selected = params.get("exception");
  const [result, setResult] = useState<DecisionResult | null>(null);
  const selectedButton = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);
  const confirmation = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (result) confirmation.current?.focus();
  }, [result]);

  function select(key: string, value: string) {
    if (key === "exception" && value === selected) {
      focusComparison(panel.current);
      return;
    }
    const next = new URLSearchParams(params);
    next.set("tab", "review");
    if (key !== "exception") next.delete("exception");
    next.set(key, value);
    setResult(null);
    setParams(next, { preventScrollReset: true });
  }

  const items = useMemo(
    () =>
      (queue.data?.items ?? []).filter(
        (i) =>
          (status === "all" || i.exception.status === status) &&
          (severity === "all" || i.exception.severity === severity) &&
          (gate === "all" || (gate === "none" ? i.gate === null : i.gate === gate)),
      ),
    [queue.data, status, severity, gate],
  );

  if (queue.error) return <ErrorNote message={queue.error} onRetry={queue.reload} />;
  if (!queue.data) return <Loading what="exception queue" />;
  const chosen = items.find((i) => i.exception.id === selected) ?? null;
  const reviewer = identity?.role === "reviewer";

  return (
    <section aria-label="Exception queue" id="step-issues" className="step-section">
      {reviewer ? (
        <StepHead n={1} title="Read the draft and inspect the evidence">
          <a href={api.exportUrl(run.id, "ic-note-pdf")} target="_blank" rel="noreferrer">Open the draft IC note ↗</a>
        </StepHead>
      ) : (
        <StepHead n={1} title="Resolve the flagged items" />
      )}
      <details className="queue-filters">
        <summary>
          Filter <span className="muted small">· {items.length}</span>
        </summary>
      <div className="toolbar">
        <label>
          Status
          <select value={status} onChange={(e) => select("status", e.target.value)}>
            <option value="open">Open ({queue.data.counts.status.open ?? 0})</option>
            <option value="resolved">Resolved ({queue.data.counts.status.resolved ?? 0})</option>
            <option value="waived">Waived ({queue.data.counts.status.waived ?? 0})</option>
            <option value="all">All</option>
          </select>
        </label>
        <label>
          Severity
          <select value={severity} onChange={(e) => select("severity", e.target.value)}>
            <option value="all">All</option>
            {Object.entries(SEVERITY_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Interrupts the run
          <select value={gate} onChange={(e) => select("gate", e.target.value)}>
            <option value="all">All</option>
            {Object.entries(GATE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
            <option value="none">Can wait for sign-off</option>
          </select>
        </label>
      </div>
      </details>
      {result && (
        <div ref={confirmation} tabIndex={-1} className="decision-result"><Outcome result={result} /></div>
      )}
      {items.length === 0 ? (
        <EmptyState title="Nothing here">No exceptions match these filters.</EmptyState>
      ) : (
        <div className="review-layout">
          <ul className="queue" aria-label="Queue items">
            {items.map((i) => (
              <li key={i.exception.id}>
                <button
                  className={`queue-item ${selected === i.exception.id ? "active" : ""}`}
                  ref={selected === i.exception.id ? selectedButton : null}
                  onClick={() => select("exception", i.exception.id)}
                  aria-pressed={selected === i.exception.id}
                  title={`${SEVERITY_HELP[i.exception.severity] ?? ""}${i.gate ? ` · ${GATE_HELP[i.gate]}` : ""}`}
                >
                  <span className="row-between">
                    <strong>{i.exception.title}</strong>
                    <Badge tone={severityTone(i.exception.severity)}>{SEVERITY_LABELS[i.exception.severity]}</Badge>
                  </span>
                  {i.exception.status !== "open" && <span className="small muted">Done · {i.exception.status}</span>}
                </button>
              </li>
            ))}
          </ul>
          <div>
            {chosen ? (
              <ComparisonPanel
                key={chosen.exception.id}
                panel={panel}
                run={run}
                item={chosen}
                actor={actor}
                specs={specs}
                onReturn={() => selectedButton.current?.focus()}
                onDecided={(decision) => {
                  setResult(decision);
                  queue.reload();
                  onChanged();
                }}
              />
            ) : (
              <EmptyState title="Choose an item">
                {demo || identity?.role === "reviewer" ? "Pick an exception to inspect its sources." : "Pick an exception to compare its sources and record a decision."}
              </EmptyState>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ sign-off

function DecisionLog({ runId, version }: { runId: string; version: string }) {
  const events = useLoad(() => reviewApi.events(runId), [runId, version]);
  if (events.error) return <ErrorNote message={events.error} onRetry={events.reload} />;
  if (!events.data?.length) return null;
  return (
    <details className="decision-log">
      <summary>Decision history ({events.data.length})</summary>
      <ol className="audit">
        {[...events.data].reverse().map(event => (
          <li key={event.id}>
            <strong>{event.action}</strong> by {event.actor} · {formatDateTime(event.created_at)}
            <div>{event.rationale}</div>
          </li>
        ))}
      </ol>
    </details>
  );
}

function SignOff({ runId, actor, version }: { runId: string; actor: string; version: string }) {
  const identity = useIdentity();
  const reviewer = identity?.role === "reviewer";
  const status = useLoad(() => reviewApi.signoff(runId), [runId, version]);
  const [note, setNote] = useState({ forVersion: "", text: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (status.error) return <ErrorNote message={status.error} onRetry={status.reload} />;
  if (!status.data) return <Loading what="sign-off" />;
  const s = status.data;
  const expected = s.decision_version;
  const stale = !!note.text && note.forVersion !== expected;
  const rationale = stale ? "" : note.text;
  const setRationale = (text: string) => setNote({ forVersion: expected, text });
  const lastSubmission = s.maker ?? s.history.filter(h => h.stage === "maker").at(-1);
  const rejected = lastSubmission?.status === "rejected";
  const showDecision = reviewer ? Boolean(s.maker && !s.approval_valid) : !s.maker;
  const showRelease = reviewer && !identity.evaluation && !s.release;

  async function act(kind: "submit" | "approve" | "reject" | "release") {
    setError(null);
    if (!actor.trim()) return setError("Sign in again to record a decision.");
    if (rationale.trim().length < 3) return setError("A rationale is required for every sign-off decision.");
    setBusy(true);
    try {
      await reviewApi[kind](runId, { actor, rationale, expected_version: expected });
      setRationale("");
      status.reload();
    } catch (err) {
      setError(errorText(err));
      status.reload();
    } finally {
      setBusy(false);
    }
  }

  const pending = s.policies.filter((p) => p.pending).length;
  return (
    <>
    <section className="card step-section" id="policy" aria-label="Policy rules">
      <StepHead n={2} title="Check the bank's policy rules">
        {pending ? `${pending} pending` : ""}
      </StepHead>
      <div className="table-wrap" role="region" aria-label="Policy results" tabIndex={0}>
        <table className="table policy-table" aria-label="Policy outcomes">
          <thead>
            <tr>
              <th>Rule</th>
              <th>Criterion</th>
              <th>Outcome</th>
              <th>Decided by</th>
            </tr>
          </thead>
          <tbody>
            {s.policies.map((p) => (
              <tr key={p.rule_id}>
                <td>{p.rule_id}</td>
                <td>{p.criterion}</td>
                <td>
                  <Badge tone={p.failed ? "bad" : p.pending ? "warn" : "good"}>
                    {p.pending ? "Pending" : p.outcome.replace("_", " ")}
                  </Badge>
                </td>
                <td>{p.actor ?? (p.source === "engine" ? "engine (manual review)" : "-")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
    <section className="card step-section" id="signoff" aria-label="Maker-checker sign-off">
      <StepHead n={3} title={reviewer ? "Approve or reject the submission" : "Submit the draft for approval"} />
      {(s.maker || rejected) && (
        <p className={rejected ? "note note-warn" : "note note-good"} role="status">
          {rejected ? "Rejected. The analyst must revise and resubmit." :
            s.release ? "Released." : s.approval_valid ? "Approved by the reviewer." :
              reviewer ? "Awaiting your decision." : "Submitted for independent review."}
          {identity?.evaluation && (rejected || s.approval_valid || !reviewer) &&
            " Download the audit or use the role menu to start a new case."}
        </p>
      )}
      {reviewer && s.maker && <p><strong>Analyst’s note</strong> · {s.maker.rationale}</p>}

      <dl className="signoff">
        <dt>Maker</dt>
        <dd>{lastSubmission ? `${lastSubmission.actor} · ${formatDateTime(lastSubmission.created_at)}` : "not submitted"}</dd>
        <dt>Checker</dt>
        <dd>{s.checker ? `${s.checker.actor} · ${formatDateTime(s.checker.created_at)}` : "not approved"}</dd>
        <dt>Release</dt>
        <dd>
          {identity?.evaluation ? "Disabled for this exercise" : s.release ? (
            <>
              released by {s.release.actor} · {formatDateTime(s.release.created_at)} ·{" "}
              <a href={reviewApi.releaseUrl(runId)} download>
                Released package (ZIP)
              </a>
            </>
          ) : (
            s.approval_valid ? "Approved for release" : "blocked until an authorised checker approves"
          )}
        </dd>
      </dl>

      {!identity?.evaluation && !s.authorized_approvers_configured && (
        <div className="note note-warn">No authorised approvers are configured (AURIS_AUTHORIZED_APPROVERS), so nothing can be approved.</div>
      )}
      {s.submit_blockers.length > 0 && (
        <div className="note note-warn">
          <div>
            <strong>Not ready for sign-off</strong>
            <ul>
              {s.submit_blockers.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
      {stale && <p role="alert" className="note note-warn">The submission changed while you were writing. Review the new version before entering a reason.</p>}
      {!demo && (showDecision || showRelease) && (
        <>
          <Rationale value={rationale} onChange={setRationale} label="Sign-off rationale (required)"
            disabled={busy} />
          <div className="toolbar">
            {!reviewer && (
              <button className="btn btn-primary" disabled={busy || !s.can_submit} onClick={() => act("submit")}>
                Submit as maker
              </button>
            )}
            {reviewer && showDecision && <>
              <button className="btn btn-primary" disabled={busy} onClick={() => act("approve")}>
                Approve as checker
              </button>
              <button className="btn" disabled={busy} onClick={() => act("reject")}>Reject</button>
            </>}
            {showRelease && (
              <button className="btn btn-primary" disabled={busy || !s.can_release} onClick={() => act("release")}>
                Release
              </button>
            )}
          </div>
        </>
      )}
      {error && <ErrorNote message={error} />}
      {!demo && <DecisionLog runId={runId} version={version + s.history.map(h => h.id + h.status).join()} />}
      {s.history.length > 0 && (
        <details>
          <summary>Sign-off history ({s.history.length})</summary>
          <ul className="audit">
            {s.history.map((h) => (
              <li key={h.id}>
                {h.stage} by {h.actor} · {formatDateTime(h.created_at)} · <strong>{h.status}</strong>
                {h.closed_reason && ` (${h.closed_reason})`} — {h.rationale}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
    </>
  );
}

// ------------------------------------------------------------------ AI-generated analysis

const NARRATIVE_TONE: Record<NarrativeSectionRow["status"], "good" | "warn" | "bad" | "neutral"> = {
  draft: "warn",
  accepted: "good",
  rejected: "bad",
  stale: "bad",
  superseded: "neutral",
};

function sourceText(row: NarrativeSectionRow, citations: string[]): string {
  return citations
    .map((c) => {
      const s = row.sources[c];
      if (!s) return c;
      if (s.type !== "metric") return `${c}: ${s.citation ?? s.key}`;
      const pages = (s.documents ?? []).map((d) => `${d.document} p.${d.page ?? "?"}`);
      return `${c}: AURIS calculation ${s.key}${pages.length ? ` from ${pages.join(", ")}` : ""}`;
    })
    .join("; ");
}

function NarrativePanel({ runId, actor, version, onChanged }: { runId: string; actor: string; version: string; onChanged: () => void }) {
  const state = useLoad(() => reviewApi.narrative(runId), [runId, version]);
  const [rationale, setRationale] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (state.error) return <ErrorNote message={state.error} onRetry={state.reload} />;
  if (!state.data) return <Loading what="AI-generated analysis" />;
  const n = state.data;

  async function run(action: () => Promise<unknown>) {
    setError(null);
    if (!actor.trim()) return setError("Sign in again to record a decision.");
    setBusy(true);
    try {
      await action();
      onChanged();
    } catch (err) {
      setError(errorText(err));
      state.reload();
    } finally {
      setBusy(false);
    }
  }

  function decide(row: NarrativeSectionRow, accept: boolean) {
    const why = (rationale[row.id] ?? "").trim();
    if (why.length < 3) return setError("A rationale is required to accept or reject analysis.");
    void run(async () => {
      const who = { actor, rationale: why, section_id: row.id };
      const submit = accept ? reviewApi.acceptNarrative : reviewApi.rejectNarrative;
      await submit(runId, row.section_key, who);
      setRationale((r) => ({ ...r, [row.id]: "" }));
    });
  }

  return (
    <section className="card" aria-label="AI-generated analysis">
      <h3>AI-generated analysis</h3>
      <p className="small muted">
        Written by a model from verified facts and system calculations only. Code checks every paragraph (citations, numbers,
        no recommendation language) before it is shown here. Accepted sections appear in the IC Note labelled “{n.label}”.
        The recommendation and approval are never generated.
      </p>
      {!n.enabled && <div className="note">{n.reason}</div>}
      <div className="toolbar">
        <button className="btn" disabled={busy || !n.enabled} onClick={() => run(() => reviewApi.generateNarrative(runId, actor))}>
          {n.sections.length ? "Generate again" : "Generate analysis"}
        </button>
        {n.provider && <span className="small muted">Provider: {n.provider}</span>}
      </div>
      {error && <ErrorNote message={error} />}
      {n.sections.length === 0 && <EmptyState title="No analysis yet" />}
      {n.sections.map((row) => (
        <article key={row.id} className="narrative" aria-label={`Analysis: ${n.headings[row.section_key] ?? row.section_key}`}>
          <h4>
            {n.headings[row.section_key] ?? row.section_key}{" "}
            <Badge tone={NARRATIVE_TONE[row.status]}>{row.status}</Badge>{" "}
            <span className="small muted">
              revision {row.revision} · {row.model ?? row.provider} · {formatDateTime(row.created_at)}
            </span>
          </h4>
          {row.stale_reason && <div className="note note-warn">Withdrawn from the note: {row.stale_reason}</div>}
          {row.paragraphs.length === 0 && <p className="small muted">No paragraph passed the checks.</p>}
          {row.paragraphs.map((p, i) => (
            <div key={i} className="narrative-paragraph">
              <p>{p.risk_flag ? <strong>Risk flag: </strong> : null}{p.text}</p>
              <p className="small muted">Source: {sourceText(row, p.citations)}</p>
            </div>
          ))}
          {row.rejected.length > 0 && (
            <details>
              <summary>Refused by the checks ({row.rejected.length})</summary>
              <ul className="audit">
                {row.rejected.map((r, i) => (
                  <li key={i}>
                    “{r.text}” — {r.reasons.join("; ")}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {row.reviewed_by && (
            <p className="small">
              {row.status === "accepted" ? "Accepted" : "Reviewed"} by {row.reviewed_by}
              {row.reviewed_at ? ` · ${formatDateTime(row.reviewed_at)}` : ""} — {row.review_rationale}
            </p>
          )}
          {(row.status === "draft" || row.status === "accepted") && (
            <>
              <Rationale
                value={rationale[row.id] ?? ""}
                onChange={(v) => setRationale((r) => ({ ...r, [row.id]: v }))}
                label="Review rationale (required)"
              />
              <div className="toolbar">
                <button
                  className="btn btn-primary"
                  disabled={busy || row.status !== "draft" || row.paragraphs.length === 0}
                  onClick={() => decide(row, true)}
                >
                  Accept
                </button>
                <button className="btn" disabled={busy} onClick={() => decide(row, false)}>
                  Reject
                </button>
              </div>
            </>
          )}
        </article>
      ))}
    </section>
  );
}

// ------------------------------------------------------------------ lineage

const COLUMNS: LineageNode["type"][] = ["source", "field", "formula", "metric", "policy", "section"];
const COLUMN_LABELS: Record<LineageNode["type"], string> = {
  source: "Source",
  field: "Field",
  formula: "Formula",
  metric: "Metric",
  policy: "Policy test",
  section: "Report section",
};

function LineageView({ runId, version }: { runId: string; version: string }) {
  const all = useLoad(() => reviewApi.lineage(runId), [runId, version]);
  const [focus, setFocus] = useState("");
  const focused = useLoad(() => (focus ? reviewApi.lineage(runId, focus) : Promise.resolve(null)), [runId, focus, version]);

  if (all.error) return <ErrorNote message={all.error} onRetry={all.reload} />;
  if (!all.data) return <Loading what="lineage" />;
  const choices = all.data.nodes.filter((n) => n.type === "metric" || n.type === "policy" || n.type === "section");
  const graph = focus ? focused.data : null;

  return (
    <section aria-label="Lineage">
      <p className="small muted">
        Pick a figure, rule or report section to see every document, fact and formula behind it.
      </p>
      <label>
        Trace
        <select value={focus} onChange={(e) => setFocus(e.target.value)}>
          <option value="">— choose a metric, policy test or report section —</option>
          {choices.map((n) => (
            <option key={n.id} value={n.id}>
              {COLUMN_LABELS[n.type]}: {n.label}
            </option>
          ))}
        </select>
      </label>
      {graph && (
        <div className="lineage" role="list">
          {COLUMNS.map((type) => (
            <div key={type} className="lineage-col" role="listitem">
              <h4>{COLUMN_LABELS[type]}</h4>
              {graph.nodes
                .filter((n) => n.type === type)
                .map((n) => (
                  <div key={n.id} className={`lineage-node ${n.id === focus ? "active" : ""}`}>
                    <strong>{n.label}</strong>
                    {"value" in n && n.value != null && <div className="small">{String(n.value)}</div>}
                    {"outcome" in n && <div className="small">{String(n.outcome).replace("_", " ")}</div>}
                    {"freshness" in n && n.freshness === "stale" && <Badge tone="warn">stale</Badge>}
                  </div>
                ))}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ the guide

/** Three steps across the top: where the work stands, and a link to each part. */
function Steps({ runId, version, reviewer }: { runId: string; version: string; reviewer: boolean }) {
  const queue = useLoad(() => reviewApi.queue(runId), [runId, version]);
  const sign = useLoad(() => reviewApi.signoff(runId), [runId, version]);
  if (!queue.data || !sign.data) return null;
  const gates = queue.data.gates.length;
  const s = sign.data;
  const pending = s.policies.filter((p) => p.pending).length;
  const last = s.maker ?? s.history.filter((h) => h.stage === "maker").at(-1);
  const rejected = last?.status === "rejected";
  const decided = s.approval_valid || rejected;
  const steps = reviewer
    ? [
        { href: "#step-issues", title: "Read the draft", detail: "IC note and the evidence behind it", done: decided },
        { href: "#policy", title: "Check the policy rules", detail: "outcomes the analyst recorded", done: decided },
        {
          href: "#signoff",
          title: "Approve or reject",
          detail: decided ? (rejected ? "Rejected, with your reason" : "Approved") : "with a reason",
          done: decided,
        },
      ]
    : [
        {
          href: "#step-issues",
          title: "Resolve flagged items",
          detail: gates ? `${gates} item(s) need your decision` : "All required items decided",
          done: gates === 0,
        },
        {
          href: "#policy",
          title: "Check the policy rules",
          detail: pending ? `${pending} rule(s) pending` : "Every rule has an outcome",
          done: pending === 0,
        },
        {
          href: "#signoff",
          title: "Submit for approval",
          detail: last && !rejected ? "Sent to the checker" : rejected ? "Rejected: revise and resubmit" : "Write a reason and submit",
          done: Boolean(last && !rejected),
        },
      ];
  const now = steps.findIndex((x) => !x.done);
  return (
    <nav className="steps-guide" aria-label="Review steps">
      <ol>
        {steps.map((x, i) => (
          <li key={x.title} className={x.done ? "done" : i === now ? "now" : undefined}>
            <a href={x.href} aria-current={i === now ? "step" : undefined}>
              <span className="step-no" aria-hidden="true">{x.done ? "✓" : i + 1}</span>
              <span>
                <strong>{x.title}</strong>
                <small>{x.detail}</small>
              </span>
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}

// ------------------------------------------------------------------ the tab

export default function Review({ run, specs, onRunChanged }: { run: RunRead; specs: Map<string, FieldSpecInfo>; onRunChanged: () => void }) {
  const identity = useIdentity();
  const actor = identity?.actor ?? "";
  const reviewer = identity?.role === "reviewer";
  const exercise = identity?.evaluation;
  const [version, setVersion] = useState(0);
  const [trace, setTrace] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string } | null>(null);
  const checkpoint = useLoad(() => exercise || reviewer ? Promise.resolve(null) : reviewApi.checkpoint(run.id), [run.id, run.status, version, exercise, reviewer]);
  const bump = () => setVersion((v) => v + 1);
  // Reload the panels after a decision here, and whenever the run itself moves on.
  const refresh = `${run.status}:${version}`;

  async function resume() {
    setError(null);
    setOutcome(null);
    if (!actor.trim()) return setError("Sign in again to record a decision.");
    setBusy(true);
    try {
      await reviewApi.resume(run.id, actor, note || "resumed after review");
      setNote("");
      // The server answers at once and works in the background: wait for it to settle, then say what happened.
      let latest = await factsApi.run(run.id);
      for (let i = 0; i < 40 && (latest.status === "running" || latest.status === "created"); i++) {
        await new Promise((r) => setTimeout(r, 750));
        latest = await factsApi.run(run.id);
      }
      const gates = (latest.manifest as { review_gate?: { gates?: unknown[] } } | null)?.review_gate?.gates?.length ?? 0;
      if (latest.status === "interrupted") {
        setOutcome({
          ok: false,
          text: `Resumed and re-checked, but the run is paused again: ${gates} item(s) still need a reviewer decision. Resolve them and resume again.`,
        });
      } else if (latest.status === "completed") {
        setOutcome({ ok: true, text: "Resumed: the workflow finished its review gate and completed." });
      } else {
        setOutcome({ ok: false, text: `Resumed, but the run ended as "${latest.status}".` });
      }
      onRunChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {!demo && <Steps runId={run.id} version={refresh} reviewer={reviewer} />}
      {!demo && !exercise && !reviewer && run.status === "interrupted" && <div className="review-controls">
        {!exercise && !reviewer && run.status === "interrupted" && (
          <div className="review-resume">
            <div role="status">
              <strong>The workflow is paused for review.</strong> Resolve blockers before resuming to verify
              corrections and recalculate figures.
              {checkpoint.data && (
                <details className="checkpoint-details">
                  <summary>
                    {checkpoint.data.checkpoints} checkpoints
                    {checkpoint.data.durable ? " · survives a restart" : ""}
                  </summary>
                  Workflow thread <code>{checkpoint.data.thread_id}</code>
                </details>
              )}
            </div>
            <div className="resume-actions">
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="note for the audit trail"
                aria-label="Resume note"
              />
              <button aria-busy={busy} className="btn btn-primary" onClick={resume} disabled={busy}>
                {busy ? "Resuming…" : "Resume workflow"}
              </button>
            </div>
          </div>
        )}
      </div>}
      {outcome && (
        <div className={`note ${outcome.ok ? "note-good" : "note-warn"}`} role="status">
          {outcome.text}
        </div>
      )}
      {error && <ErrorNote message={error} />}

      <Queue
        run={run}
        actor={actor}
        specs={specs}
        onChanged={() => {
          bump();
          onRunChanged();
        }}
      />
      {!demo && !exercise && !reviewer && <NarrativePanel key={run.id} runId={run.id} actor={actor} version={refresh} onChanged={bump} />}
      <SignOff runId={run.id} actor={actor} version={refresh} />
      <details className="card advanced" onToggle={(e) => e.currentTarget.open && setTrace(true)}>
        <summary>Trace any figure back to its sources (advanced)</summary>
        {trace && <LineageView runId={run.id} version={refresh} />}
      </details>
    </>
  );
}
