import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Brand from "../Brand";
import Magnifier from "../magnifier/Magnifier";
import "./landing.css";

/** How long the sunburst takes to fill in before the wipe (ms). */
export const LOAD_MS = 1900;
const RAYS = 44;
const STRIPS = 13;
/** Each strip of the wipe starts a little apart from the others: a stepped, uneven edge. */
const STRIP_DELAYS = [
  120, 40, 200, 90, 160, 10, 230, 70, 180, 30, 140, 250, 60,
];
const INTRO_KEY = "auris-intro-seen";

const ABILITIES = [
  [
    "Reads the whole packet",
    "RHP, price band ads, NSE sheets, anchor letter, rating, policy and exposure slide.",
  ],
  [
    "Cites every fact",
    "Each value keeps its document, page and the exact spot on the page.",
  ],
  [
    "Reads scans too",
    "Native text first; OCR for scanned pages, with the original crop alongside.",
  ],
  [
    "Flags what disagrees",
    "Conflicts, blanks, stale snapshots and impossible sums are raised, never hidden.",
  ],
  [
    "Checks its own sums",
    "Totals, ratios and dates are cross-checked before anyone relies on them.",
  ],
  [
    "Stays on your machine",
    "Confidential documents are read locally. Nothing leaves without approval.",
  ],
];

/** What is recorded today, and nothing more. */
const AUDIT = [
  [
    "Every file fingerprinted",
    "Each document is registered with its SHA-256 fingerprint, type, owner and the time it arrived.",
  ],
  [
    "Every fact located",
    "A fact keeps its document, page and the exact box on the page it was read from.",
  ],
  [
    "Every run recorded",
    "Each run stores the files it read and the workflow, extractor and OCR versions that read them.",
  ],
  [
    "Nothing overwritten",
    "When sources disagree, every competing value is kept and the conflict is raised for a person.",
  ],
];

const STEPS = [
  ["01", "AI reads", "Text, tables and scans become structured, cited facts."],
  [
    "02",
    "Code calculates",
    "Ratios, valuation, limits and policy tests run as plain, versioned code.",
  ],
  [
    "03",
    "People approve",
    "Analysts resolve, correct with a reason and approve. Nothing is decided for them.",
  ],
];

function Mark({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="-12 -12 24 24" aria-hidden="true">
      {Array.from({ length: 12 }, (_, k) => (
        <line
          key={k}
          x1="0"
          y1="-4.5"
          x2="0"
          y2="-10"
          transform={`rotate(${k * 30})`}
        />
      ))}
    </svg>
  );
}

/** The opening: a sunburst fills in ray by ray, then strips of light wipe across from the right. */
function Intro({
  onReveal,
  onDone,
}: {
  onReveal: () => void;
  onDone: () => void;
}) {
  const [wiping, setWiping] = useState(false);
  useEffect(() => {
    const timers = [
      window.setTimeout(() => setWiping(true), LOAD_MS),
      window.setTimeout(onReveal, LOAD_MS + 900), // every strip covers the screen by now
      window.setTimeout(onDone, LOAD_MS + 1500 + 300),
    ];
    return () => timers.forEach((t) => window.clearTimeout(t));
  }, [onReveal, onDone]);

  return (
    <div
      className={`mx-intro ${wiping ? "is-wiping" : ""}`}
      aria-hidden="true"
      onClick={onDone}
    >
      <div className="mx-intro-base">
        <svg className="mx-sun" viewBox="-100 -100 200 200">
          {Array.from({ length: RAYS }, (_, k) => (
            <g key={k} transform={`rotate(${(k / RAYS) * 360})`}>
              <line
                x1="0"
                y1="-36"
                x2="0"
                y2="-66"
                style={{ animationDelay: `${(k / RAYS) * (LOAD_MS - 400)}ms` }}
              />
            </g>
          ))}
        </svg>
      </div>
      <div className="mx-strips">
        {STRIP_DELAYS.slice(0, STRIPS).map((delay, k) => (
          <span key={k} style={{ animationDelay: `${delay}ms` }} />
        ))}
      </div>
    </div>
  );
}

/** The front door of AURIS. */
export default function Landing() {
  const [intro, setIntro] = useState(() => {
    const still =
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    let seen: boolean;
    try {
      seen = window.sessionStorage.getItem(INTRO_KEY) === "1";
    } catch {
      seen = false;
    }
    return !still && !seen;
  });
  const [on, setOn] = useState(!intro);
  const reveal = useCallback(() => setOn(true), []);
  const finish = useCallback(() => {
    setOn(true);
    setIntro(false);
    try {
      window.sessionStorage.setItem(INTRO_KEY, "1");
    } catch {
      // private mode: the intro simply plays again next time
    }
  }, []);

  return (
    <div className={`mx ${on ? "mx-on" : ""}`}>
      {intro && <Intro onReveal={reveal} onDone={finish} />}

      <section className="mx-hero" aria-labelledby="mx-title">
        <div className="mx-grid" aria-hidden="true">
          <i className="mx-v mx-v1" />
          <i className="mx-v mx-v2" />
          <i className="mx-h mx-h1" />
          <i className="mx-h mx-h2" />
        </div>

        <header className="mx-nav">
          <Link to="/" className="mx-logo" aria-label="AURIS home">
            <Brand />
            <Mark className="mx-logo-mark" />
          </Link>
          <nav aria-label="Main" className="mx-links">
            <a href="#abilities" className="mx-l1">
              Abilities
            </a>
            <a href="#how" className="mx-l2">
              How it works
            </a>
            <a href="#audit" className="mx-l3">
              Audit trail
            </a>
          </nav>
        </header>

        <div className="mx-kicker">
          <p>
            Evidence-first
            <br />
            IPO appraisal
          </p>
          <ul className="mx-tags" aria-label="Principles">
            <li>Exact decimals</li>
            <li>No silent assumptions</li>
          </ul>
        </div>
        <a href="#abilities" className="mx-scroll">
          Scroll down
        </a>

        <Magnifier className="mx-ring mx-doc" />

        <div className="mx-lede">
          <h1 id="mx-title" className="mx-title">
            <span className="mx-word">
              <span>Meet</span>
            </span>{" "}
            <span className="mx-word">
              <span>
                <Brand text="Auris" />
              </span>
            </span>
          </h1>
          <p>
            <strong>
              <Brand /> redefines IPO appraisal,
            </strong>{" "}
            reading every offer document, citing every fact to its page and
            handing reviewers a draft they can check, with{" "}
            <em>every number traceable.</em>
          </p>
          <Link to="/dashboard" className="mx-cta">
            Way to Workbench <span aria-hidden="true">→</span>
          </Link>
        </div>
      </section>

      <section id="abilities" className="mx-section">
        <p className="mx-label">Abilities</p>
        <ol className="mx-abilities">
          {ABILITIES.map(([title, text], k) => (
            <li key={title}>
              <span className="mx-num">{String(k + 1).padStart(2, "0")}</span>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section id="how" className="mx-section">
        <p className="mx-label">How it works</p>
        <div className="mx-steps">
          {STEPS.map(([n, title, text]) => (
            <div key={n} className="mx-step">
              <span className="mx-step-n">{n}</span>
              <h3>{title}</h3>
              <p>{text}</p>
            </div>
          ))}
        </div>
      </section>

      <section id="audit" className="mx-section">
        <p className="mx-label">Audit trail</p>
        <ol className="mx-abilities">
          {AUDIT.map(([title, text], k) => (
            <li key={title}>
              <span className="mx-num">{String(k + 1).padStart(2, "0")}</span>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <footer id="connect" className="mx-section mx-connect">
        <p className="mx-label">Get started</p>
        <Link to="/dashboard" className="mx-big-link">
          Open the workbench <span aria-hidden="true">→</span>
        </Link>
        <div className="mx-foot">
          <span>
            <Brand /> · AI extracts · Code calculates · Humans approve
          </span>
          <Link to="/documents">Documents</Link>
          <Link to="/runs">Runs</Link>
          <Link to="/reports">Reports</Link>
        </div>
      </footer>
    </div>
  );
}
