import { useState } from "react";
import { Link } from "react-router-dom";
import { factsApi, type RedFlag, type RedFlagInput } from "../api";
import { Badge, EmptyState, ErrorNote, Loading } from "../components";
import { formatValue } from "../format";
import { useLoad } from "../hooks";
import "./redflags.css";

function shown(input: RedFlagInput): string {
  const negative = input.value.startsWith("-");
  const text = formatValue({
    value_decimal: negative ? input.value.slice(1) : input.value,
    value_text: null,
    normalized_unit: input.unit,
    validation_status: "valid",
  });
  return negative ? `−${text}` : text;
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** "3M to 30 Jun 2026", "As at 30 Jun 2026", or the financial year as it is. */
function periodName(period: string): string {
  const part = /^(?:(\d{1,2}M)_to_|AS_AT_)(\d{4}-\d{2}-\d{2})$/.exec(period);
  if (!part) return period;
  const date = day.format(new Date(part[2]!));
  return part[1] ? `${part[1]} to ${date}` : `As at ${date}`;
}

function Evidence({ input }: { input: RedFlagInput }) {
  const body = (
    <>
      <span className="flag-fact">{input.label} · {periodName(input.period)}</span>
      <strong>{shown(input)}</strong>
      <span className="flag-page">
        {input.page ? `${input.statement} p.${input.page}` : `${input.statement} · no page`}
        {input.needs_review ? " · awaiting review" : ""}
      </span>
    </>
  );
  if (!input.document_id || !input.page) return <li><span className="flag-chip">{body}</span></li>;
  const evidence = input.evidence_id ? `&evidence=${input.evidence_id}` : "";
  return (
    <li>
      <Link className="flag-chip" to={`/documents/${input.document_id}?page=${input.page}${evidence}`} title={input.filename ?? undefined}>
        {body}
      </Link>
    </li>
  );
}

function Flag({ flag }: { flag: RedFlag }) {
  const high = flag.severity === "high";
  return (
    <article className={`flag${high ? " flag-high" : ""}`} aria-label={flag.title}>
      <header>
        <Badge tone={high ? "bad" : "warn"}>{high ? "High" : "Watch"}</Badge>
        <h4>{flag.title}</h4>
      </header>
      <ul className="flag-findings">
        {flag.findings.map((text) => <li key={text}>{text}</li>)}
      </ul>
      {flag.question && (
        <p className="flag-ask"><span>Ask management</span>{flag.question}</p>
      )}
      <ul className="flag-evidence" aria-label="Evidence">
        {flag.inputs.map((input) => <Evidence key={`${input.field_key}-${input.period}`} input={input} />)}
      </ul>
      <p className="flag-rule">Rule: {flag.rule}</p>
    </article>
  );
}

/** The questions as plain text, ready to paste into a committee note or an email. */
export function questionList(flags: RedFlag[]): string {
  return flags
    .filter((f) => f.status === "flag" && f.question)
    .map((f, i) => `${i + 1}. ${f.question}\n   Why: ${f.findings.join(" ")}`)
    .join("\n");
}

export default function RedFlags({ runId }: { runId: string }) {
  const flags = useLoad(() => factsApi.redFlags(runId), [runId]);
  const [copied, setCopied] = useState<"ok" | "failed" | null>(null);

  if (flags.error) return <ErrorNote message={flags.error} onRetry={flags.reload} />;
  if (!flags.data) return <Loading what="red flags" />;

  const raised = flags.data.filter((f) => f.status === "flag");
  const clear = flags.data.filter((f) => f.status === "clear");
  const unchecked = flags.data.filter((f) => f.status === "not_checked");

  async function copy() {
    try {
      await navigator.clipboard.writeText(questionList(raised));
      setCopied("ok");
    } catch {
      setCopied("failed");
    }
  }

  return (
    <section className="flags" aria-label="Red flags">
      <div className="card flags-head">
        <div>
          <h3>What deserves a question</h3>
          <p className="muted small">
            Worked out by code from cited figures. These are screening prompts for the reviewer, not a recommendation.
          </p>
        </div>
        <ul className="flags-tally" aria-label="Summary">
          <li className="bad"><strong>{raised.filter((f) => f.severity === "high").length}</strong> high</li>
          <li className="warn"><strong>{raised.filter((f) => f.severity !== "high").length}</strong> watch</li>
          <li className="good"><strong>{clear.length}</strong> clear</li>
          <li><strong>{unchecked.length}</strong> not checked</li>
        </ul>
        {raised.length > 0 && (
          <div className="flags-copy">
            <button type="button" className="btn" onClick={copy}>Copy the questions</button>
            <span role="status" className="small muted">
              {copied === "ok" && "Copied"}
              {copied === "failed" && "Could not copy. Select the text instead."}
            </span>
          </div>
        )}
      </div>

      {raised.length === 0 && (
        <EmptyState title="Nothing flagged">
          {clear.length
            ? "The checks that could run found nothing to question. See below for what could not be checked."
            : "No check could run yet: the documents do not give the figures needed."}
        </EmptyState>
      )}
      {raised.length > 0 && <div className="flags-grid">{raised.map((f) => <Flag key={f.key} flag={f} />)}</div>}

      {(clear.length > 0 || unchecked.length > 0) && (
        <div className="card flags-rest">
          {clear.length > 0 && (
            <ul aria-label="Clear checks">
              {clear.map((f) => (
                <li key={f.key}><Badge tone="good">Clear</Badge><span><strong>{f.topic}</strong><small>{f.rule}</small></span></li>
              ))}
            </ul>
          )}
          {unchecked.length > 0 && (
            <ul aria-label="Checks that could not run">
              {unchecked.map((f) => (
                <li key={f.key}><Badge tone="neutral">Not checked</Badge><span><strong>{f.topic}</strong><small>{f.reason}</small></span></li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
