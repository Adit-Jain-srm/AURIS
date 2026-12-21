import { Link } from "react-router-dom";
import { factsApi, type SumCheck, type TieResult } from "../api";
import { Badge, ErrorNote, Loading } from "../components";
import { useLoad } from "../hooks";
import "./selfcheck.css";

/** The page of the total itself, which is the first input. */
function pageLink(result: TieResult): string | null {
  const total = result.inputs[0];
  if (!total?.document_id || !total.page) return null;
  const evidence = total.evidence_id ? `&evidence=${total.evidence_id}` : "";
  return `/documents/${total.document_id}?page=${total.page}${evidence}`;
}

function Period({ result }: { result: TieResult }) {
  const label = `${result.ok ? "✓" : "!"} ${result.period_name}`;
  const hint = `Read ${result.printed}, parts give ${result.worked}`;
  const className = `tie-period${result.ok ? "" : " tie-off"}`;
  const link = pageLink(result);
  return link ? (
    <Link className={className} to={link} title={hint}>{label}</Link>
  ) : (
    <span className={className} title={hint}>{label}</span>
  );
}

function Row({ identity }: { identity: SumCheck }) {
  const off = identity.results.filter((r) => !r.ok);
  return (
    <li>
      <strong>{identity.title}</strong>
      {identity.results.length === 0 ? (
        <span className="tie-none"><Badge tone="neutral">Not checked</Badge> The figures for this were not all read.</span>
      ) : (
        <span className="tie-periods">
          {identity.results.map((r) => <Period key={r.period} result={r} />)}
        </span>
      )}
      {off.map((r) => (
        <small key={r.period}>
          {r.period_name}: read {r.printed}, parts give {r.worked} (difference {r.difference}). A line may sit between
          them. Open the page and check.
        </small>
      ))}
    </li>
  );
}

export default function SelfCheck({ runId }: { runId: string }) {
  const checks = useLoad(() => factsApi.selfCheck(runId), [runId]);
  if (checks.error) return <ErrorNote message={checks.error} onRetry={checks.reload} />;
  if (!checks.data) return <Loading what="checks" />;

  const all = checks.data.flatMap((i) => i.results);
  const good = all.filter((r) => r.ok).length;
  return (
    <section className="card ties" aria-label="Self-check">
      <header>
        <div>
          <h3>{all.length ? `${good} of ${all.length} sums tie out` : "No sum could be checked"}</h3>
          <p className="muted small">
            Totals that were read are compared with their parts. Agreement is evidence the figures were read correctly;
            it says nothing about figures that are in no sum. Amounts are in ₹ crore, margins in %.
          </p>
        </div>
        {all.length > 0 && (
          <Badge tone={good === all.length ? "good" : "warn"}>
            {good === all.length ? "All agree" : `${all.length - good} to look at`}
          </Badge>
        )}
      </header>
      <ul>{checks.data.map((identity) => <Row key={identity.key} identity={identity} />)}</ul>
    </section>
  );
}
