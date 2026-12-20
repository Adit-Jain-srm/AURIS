import { useEffect, useState } from "react";
import { factsApi, type WhatIfFigure, type WhatIfRead } from "../api";
import "./whatif.css";

// Group whole rupees the Indian way and keep the engine's exact decimals.
function crore(value: string): string {
  const [whole = "", frac] = value.split(".");
  const grouped = /^-?\d+$/.test(whole) ? Number(whole).toLocaleString("en-IN") : whole;
  return `₹${grouped}${frac !== undefined ? "." + frac : ""} crore`;
}

const REASONS: Record<string, string> = {
  missing_input: "an input is missing",
  invalid_fact: "an input needs review",
  period_incompatible: "the EPS year does not match",
  zero_denominator: "EPS is zero",
  negative_denominator: "EPS is negative",
};

function shown(figure: WhatIfFigure | null, format: (v: string) => string) {
  if (figure?.status === "computed" && figure.value != null) return <strong>{format(figure.value)}</strong>;
  const why = figure?.blocking_reasons.map((r) => REASONS[r] ?? r.replace(/_/g, " ")).join(", ");
  return <strong className="whatif-blocked" title={why}>Blocked{why ? `: ${why}` : ""}</strong>;
}

/** Try another price on this run's own facts. Same engine formulas; nothing is saved. */
export default function WhatIf({ runId }: { runId: string }) {
  const [data, setData] = useState<WhatIfRead | null>(null);
  const [price, setPrice] = useState("");
  // A what-if is optional: if the server cannot answer (an older server), the panel stays hidden.
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    const wait = setTimeout(() => {
      factsApi
        .whatIf(runId, price || undefined)
        .then((next) => {
          if (!live) return;
          setData(next);
          setFailed(false);
        })
        .catch(() => live && setFailed(true));
    }, price ? 180 : 0);
    return () => {
      live = false;
      clearTimeout(wait);
    };
  }, [runId, price]);

  if (!data || data.blocked || (failed && !price)) return null; // nothing to try
  const floor = Number(data?.floor ?? 0);
  const cap = Number(data?.cap ?? 0);
  const min = Math.max(1, Math.floor(floor * 0.8));
  const max = Math.ceil(cap * 1.2);
  const value = price || data?.price || "";
  const mcap = data?.market_cap?.status === "computed" ? Number(data.market_cap.value) : null;
  const limit = data?.mcap_min != null ? Number(data.mcap_min) : null;

  return (
    <section className="card whatif" aria-label="Price what-if">
      <div className="whatif-head">
        <div>
          <h3>What if the price were…</h3>
          <p className="muted small">Same facts, same formulas, one price changed. Try any price.</p>
        </div>
        <span className="whatif-chip">Nothing is saved</span>
      </div>
      {failed && <p className="muted small">Could not work out that price. Try another.</p>}
      {(
        <>
          <div className="whatif-controls">
            <input
              type="range"
              min={min}
              max={max}
              step={1}
              value={Number(value) || cap}
              onChange={(e) => setPrice(e.target.value)}
              aria-label="Price per share"
            />
            <label className="whatif-price">
              ₹
              <input
                type="text"
                inputMode="decimal"
                value={value}
                // Clicking in selects the price, so typing replaces it instead of adding digits.
                onFocus={(e) => e.currentTarget.select()}
                onChange={(e) => {
                  const next = e.target.value.replace(/[^\d.]/g, "");
                  if (/^\d{0,7}(\.\d{0,2})?$/.test(next)) setPrice(next);
                }}
                aria-label="Price per share in rupees"
              />
              per share
            </label>
            <span className="muted small">Price band ₹{data.floor}–{data.cap}</span>
          </div>
          <div className="whatif-out" aria-live="polite">
            <div>
              <span>P/E on diluted EPS</span>
              {shown(data.pe, (v) => `${v}×`)}
            </div>
            <div>
              <span>Post-issue market cap</span>
              {shown(data.market_cap, crore)}
            </div>
            {limit != null && (
              <div>
                <span>Against the policy minimum of {crore(String(limit))}</span>
                {mcap == null ? <strong>—</strong> : (
                  <strong className={mcap >= limit ? "whatif-good" : "whatif-bad"}>
                    {mcap >= limit ? "Above" : "Below"}
                  </strong>
                )}
                <small className="muted">Indicative only. The rule outcome stays with the reviewer.</small>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
