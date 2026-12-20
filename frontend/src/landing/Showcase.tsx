import { useState } from "react";
import { ArrowRight, Check, FileText, ShieldCheck, TriangleAlert, Info } from "lucide-react";
import { Link } from "react-router-dom";

// A drawn copy of the review screen with the synthetic Example Optics case. It is a picture of
// the product, so it stays out of the accessibility tree apart from its caption.
const issues = [
  {
    title: "Anchor allocation price",
    tag: "Blocking",
    tone: "bad",
    source: "anchor_allocation.pdf · p. 1",
    quote: ["Anchor Investor Allocation Price of ", "Rs 105", " per Equity Share"],
    entered: "Entered: ₹150",
    action: "Adopt ₹105",
  },
  {
    title: "Credit rating rule R01",
    tag: "Decide",
    tone: "warn",
    source: "rating_rationale.pdf · p. 1",
    quote: ["Long Term Rating ", "Crisil BBB/Stable", " (Assigned)"],
    entered: "Policy: BBB or better, stable",
    action: "Record decision",
  },
  {
    title: "P/E against peer group",
    tag: "Info",
    tone: "info",
    source: "price_band_ad.pdf · p. 1",
    quote: ["AVERAGE INDUSTRY PEER GROUP P/E RATIO OF ", "30.00", " TIMES"],
    entered: "Issue P/E: 21.00×",
    action: "Note for the IC",
  },
] as const;

const points = [
  { icon: FileText, title: "Every figure has a page", body: "Open any number and see the line it came from." },
  { icon: TriangleAlert, title: "Conflicts come first", body: "Mismatches between documents are raised before drafting." },
  { icon: ShieldCheck, title: "Nothing ships unsigned", body: "Each correction needs a reason. A checker approves." },
];

export default function Showcase() {
  const [pick, setPick] = useState(0);
  const issue = issues[pick]!;
  return (
    <section className="showcase" aria-labelledby="showcase-title">
      <div className="story-width">
        <div className="showcase-head">
          <span className="eyeline">The workbench</span>
          <h2 id="showcase-title">
            One screen for the <span>whole appraisal.</span>
          </h2>
          <p>Facts, exceptions, calculations and drafts sit together. Pick an exception to see its source.</p>
        </div>

        <figure className="window">
          <div className="window-bar" aria-hidden="true">
            <i />
            <i />
            <i />
            <span>auris · runs · example-optics</span>
          </div>
          <div className="window-body">
            <div className="peek-stats" aria-hidden="true">
              {[
                ["Facts", "195", "from 233 readings"],
                ["Need review", "17", "open"],
                ["Serious exceptions", "2", "blocking"],
                ["Mandatory fields", "54/54", "complete"],
              ].map(([k, v, s]) => (
                <div key={k}>
                  <small>{k}</small>
                  <b>{v}</b>
                  <em>{s}</em>
                </div>
              ))}
            </div>
            <div className="peek-split">
              <div className="peek-list" role="group" aria-label="Example exceptions">
                {issues.map((it, i) => (
                  <button
                    type="button"
                    key={it.title}
                    aria-pressed={pick === i}
                    onClick={() => setPick(i)}
                    className={pick === i ? "on" : undefined}
                  >
                    <span>{it.title}</span>
                    <small className={`tag ${it.tone}`}>{it.tag}</small>
                  </button>
                ))}
              </div>
              <div className="peek-source" aria-live="polite" key={pick}>
                <div className="peek-file">
                  <FileText size={15} aria-hidden="true" /> {issue.source}
                </div>
                <div className="peek-page" aria-hidden="true">
                  <i />
                  <i />
                  <p>
                    {issue.quote[0]}
                    <mark>{issue.quote[1]}</mark>
                    {issue.quote[2]}
                  </p>
                  <i />
                  <i className="short" />
                </div>
                <div className="peek-decide">
                  <span>
                    <Info size={15} aria-hidden="true" /> {issue.entered}
                  </span>
                  <span className="peek-btn" aria-hidden="true">
                    <Check size={15} /> {issue.action}
                  </span>
                </div>
              </div>
            </div>
          </div>
          <figcaption>Synthetic Example Optics case, as it opens in the workbench.</figcaption>
        </figure>

        <ul className="peek-points">
          {points.map(({ icon: Icon, title, body }) => (
            <li key={title}>
              <Icon aria-hidden="true" />
              <h3>{title}</h3>
              <p>{body}</p>
            </li>
          ))}
        </ul>
        <Link className="try-link" to="/dashboard">
          Try the analyst exercise <ArrowRight size={18} />
        </Link>
      </div>
    </section>
  );
}
