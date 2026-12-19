import { useEffect, useMemo, useState } from "react";
import { api, type RunRead } from "../api";
import { useLoad } from "../hooks";
import FileMark from "./FileMark";
import "./reading.css";

/*
 * What a person sees while a run reads its documents: a page being scanned on the right and,
 * on the left, the steps AURIS goes through. Like the quiz generator it borrows from, the
 * steps are a story told on the clock, not a report of the job: the last one holds on
 * "Finalising" until the run is really done, and nothing claims a percentage.
 */
const STAGES = [
  { label: "Reading the documents", sub: "Text pages directly, scanned pages with OCR", at: 0 },
  { label: "Finding the facts", sub: "Every value kept with its page and position", at: 8 },
  { label: "Cross-checking sources", sub: "Where two documents disagree, it is flagged", at: 16 },
  { label: "Calculating with code", sub: "Ratios and totals are computed, never guessed", at: 24 },
  { label: "Checking the policy rules", sub: "Each rule from the bank's Investment Policy", at: 31 },
  { label: "Drafting the working and the note", sub: "Every figure cited to its page", at: 38 },
];
const HOLD = 46;
const LINES = [92, 86, 95, 62, 0, 90, 84, 93, 77, 55, 0, 94, 88, 91, 70, 0, 89, 93, 84, 60];
const KEY = [2, 7, 12, 17];
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export default function Reading({ run }: { run: RunRead }) {
  const docs = useLoad(api.documents, []);
  const files = useMemo(
    () => (docs.data ?? []).filter((d) => run.document_ids.includes(d.id)),
    [docs.data, run.document_ids],
  );
  const started = new Date(run.created_at).getTime();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, []);
  const t = Math.max(0, (now - started) / 1000);
  const stage = STAGES.reduce((at, s, i) => (t >= s.at ? i : at), 0);
  const finalising = t >= HOLD;
  // The sheet shows each of the run's files in turn.
  const shown = files.length ? files[Math.floor(t / 2.6) % files.length] : null;
  const pages = files.reduce((n, f) => n + (f.page_count ?? 0), 0);

  return (
    <section className="reading" aria-label="Reading the documents" role="status">
      <div className="reading-steps">
        <p className="reading-kicker">
          {files.length ? `${files.length} documents${pages ? ` · ${pages} pages` : ""}` : "Preparing"} ·{" "}
          <span className="reading-clock">{clock(t)}</span>
        </p>
        <h2>{finalising ? "Almost there" : "Reading the offer packet"}</h2>
        <ol>
          {STAGES.map((s, i) => {
            const done = i < stage;
            const active = i === stage;
            const next = STAGES[i + 1]?.at ?? HOLD;
            const p = Math.min(1, Math.max(0, (t - s.at) / (next - s.at)));
            return (
              <li key={s.label} className={done ? "done" : active ? "active" : undefined}>
                <span className="reading-dot" aria-hidden="true">
                  {done ? "✓" : active ? <i /> : i + 1}
                </span>
                <div>
                  <strong>{active && finalising && i === STAGES.length - 1 ? "Finalising the drafts" : s.label}</strong>
                  {active && (
                    <>
                      <small>{s.sub}</small>
                      <span className={`reading-bar${active && finalising ? " wait" : ""}`}>
                        <span style={{ width: `${p * 100}%` }} />
                      </span>
                    </>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
        <p className="reading-note">The steps describe what AURIS does. This page opens the results when they are ready.</p>
      </div>

      <div className="reading-stage" aria-hidden="true">
        <div className="reading-sheet back" />
        <div className="reading-sheet mid" />
        <div className="reading-sheet">
          <header key={shown?.id ?? "none"}>
            {shown && <FileMark name={shown.filename} />}
            <div>
              <span>Source document</span>
              <strong>{shown?.filename ?? "Offer packet"}</strong>
            </div>
          </header>
          <div className="reading-lines">
            {LINES.map((w, i) =>
              w === 0 ? (
                <i key={i} className="gap" />
              ) : (
                <i key={i} style={{ width: `${w}%`, animationDelay: `${(i / LINES.length) * 2.4}s` }}>
                  {KEY.includes(i) && <b style={{ animationDelay: `${(i / LINES.length) * 2.4 + 0.2}s` }} />}
                </i>
              ),
            )}
            <span className="reading-laser" />
          </div>
        </div>
        <div className="reading-chip one">
          <span>₹</span> Price band found
        </div>
        <div className="reading-chip two">
          <span>p.</span> Cited to its page
        </div>
      </div>
    </section>
  );
}
