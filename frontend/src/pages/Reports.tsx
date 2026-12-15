import { Badge, PageHeader } from "../components";

const DELIVERABLES = [
  {
    name: "IPO Working (XLSX)",
    contents: "Structured fields, financials, ratios, valuation, anchor analysis, limits, policy tests, sources, exceptions.",
    when: "Sprint 2",
  },
  {
    name: "Draft IC Note (DOCX / PDF)",
    contents: "Issuer and issue profile, risks, financial performance, valuation, anchor assessment, compliance status.",
    when: "Sprint 2",
  },
  {
    name: "Exception and compliance reports",
    contents: "Missing, conflicting, stale or low-confidence fields, and the outcome of every policy rule.",
    when: "Sprint 2",
  },
  {
    name: "Audit package",
    contents: "Source hashes, page lineage, reviewer changes, approvals and the run manifest.",
    when: "Sprint 2",
  },
];

export default function Reports() {
  return (
    <>
      <PageHeader
        title="Reports"
        subtitle="The four deliverables this workbench will produce. Nothing is generated yet."
      />
      <div className="note note-neutral" role="status">
        These outputs need extracted facts, calculations and policy results first, so downloads are not
        available yet. Every export will be labelled <strong>DRAFT</strong> until an authorised approver signs off.
      </div>
      <div className="cards">
        {DELIVERABLES.map((item) => (
          <article className="card" key={item.name}>
            <div className="row-between">
              <h3>{item.name}</h3>
              <Badge tone="neutral">Planned · {item.when}</Badge>
            </div>
            <p className="muted">{item.contents}</p>
            <button className="btn" disabled title="Not built yet">
              Download
            </button>
          </article>
        ))}
      </div>
    </>
  );
}
