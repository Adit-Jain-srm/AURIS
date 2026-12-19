import { useState } from "react";
import { ArrowUpRight, Check, FileScan, FunctionSquare, UserRoundCheck } from "lucide-react";

export default function Proof() {
  const [upper, setUpper] = useState(true);
  const price = upper ? 105 : 100;
  // Integer arithmetic on the source share count keeps this example exact to a lakh.
  const capLakh = 50 * price;
  const capCrore = Math.floor(capLakh / 100) + "." + String(capLakh % 100).padStart(2, "0");
  return (
    <section id="method" aria-labelledby="proof-title" className="method">
      <div className="story-width proof-grid">
        <div className="proof-heading">
          <span className="eyeline">How it works</span>
          <h2 id="proof-title">
            Follow one <br />
            figure.
          </h2>
          <p>Choose an end of the price band to see how it changes the valuation.</p>
          <div role="group" aria-label="Example issue price" className="band-toggle">
            {[false, true].map((high) => (
              <button
                type="button"
                key={String(high)}
                aria-pressed={upper === high}
                onClick={() => setUpper(high)}
              >
                {high === upper && <Check size={16} />} {high ? "₹105 cap" : "₹100 floor"}
              </button>
            ))}
          </div>
          <small>Illustrative valuation using synthetic offer data</small>
        </div>
        <ol className="ledger">
          <li>
            <FileScan aria-hidden="true" />
            <h3>AI reads the notice</h3>
            <p>
              The scanned page lists a price band of <mark>₹100 to ₹105</mark> per share and 50 lakh shares
              after the offer.
            </p>
            <a href="/examples/price-band.pdf" target="_blank" rel="noopener">
              Inspect page 1 <ArrowUpRight size={16} />
            </a>
          </li>
          <li>
            <FunctionSquare aria-hidden="true" />
            <h3>Code calculates the value</h3>
            <div className="equation" aria-live="polite" aria-atomic="true">
              <span>50,00,000 shares × ₹{price}</span>
              <strong key={price}>₹{capCrore} crore</strong>
            </div>
          </li>
          <li>
            <UserRoundCheck aria-hidden="true" />
            <h3>People approve the draft</h3>
            <p>
              An analyst resolves discrepancies and records a reason for each correction. Changes invalidate
              earlier approvals. A separate checker signs off before release.
            </p>
          </li>
        </ol>
      </div>
    </section>
  );
}
