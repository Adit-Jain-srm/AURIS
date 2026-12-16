/**
 * The sample document under the magnifier: an RHP-style "Summary Financial Information" page,
 * typeset onto a canvas at print resolution so it stays sharp under the lens.
 *
 * Every figure here is invented for illustration (and says so on the page). The rows add up the
 * way a real statement does, so the cross-check shown in the citation card is genuinely true.
 */

export const PAGE_W = 1500;
export const PAGE_H = 2121; // A4 proportions

export interface Fact {
  /** where the fact sits on the page, in page pixels: x0, y0, x1, y1 */
  rect: [number, number, number, number];
  source: string;
  label: string;
  value: string;
  check?: string;
}

export interface SamplePage {
  canvas: HTMLCanvasElement;
  facts: Fact[];
}

const INK = "#1d1a17";
const INK_SOFT = "#4a443e";
const RULE = "#8c847b";
const SERIF = '"Times New Roman", Times, "Liberation Serif", serif';

const ROWS: [string, string, string, string, boolean?][] = [
  ["Revenue from operations", "4,812.36", "3,906.14", "2,971.55"],
  ["Other income", "96.41", "74.20", "51.87"],
  ["Total income", "4,908.77", "3,980.34", "3,023.42", true],
  ["Total expenses", "3,862.19", "3,214.66", "2,540.08"],
  ["Profit before tax", "1,046.58", "765.68", "483.34", true],
  ["Tax expense", "268.11", "196.02", "121.73"],
  ["Profit for the year", "778.47", "569.66", "361.61", true],
  ["Basic earnings per share (₹)", "13.62", "9.97", "6.33"],
];

function wrap(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, width: number, lead: number) {
  const words = text.split(" ");
  const lines: string[][] = [[]];
  for (const word of words) {
    const line = lines[lines.length - 1]!;
    const trial = [...line, word].join(" ");
    if (ctx.measureText(trial).width > width && line.length) lines.push([word]);
    else line.push(word);
  }
  lines.forEach((line, k) => {
    const last = k === lines.length - 1;
    if (last || line.length < 2) {
      ctx.fillText(line.join(" "), x, y + k * lead);
      return;
    }
    // justified, as an offer document is
    const plain = line.reduce((sum, w) => sum + ctx.measureText(w).width, 0);
    const gap = (width - plain) / (line.length - 1);
    let cursor = x;
    for (const w of line) {
      ctx.fillText(w, cursor, y + k * lead);
      cursor += ctx.measureText(w).width + gap;
    }
  });
  return y + lines.length * lead;
}

export function buildSamplePage(): SamplePage | null {
  const canvas = document.createElement("canvas");
  canvas.width = PAGE_W;
  canvas.height = PAGE_H;
  const ctx = canvas.getContext?.("2d");
  if (!ctx) return null;
  const facts: Fact[] = [];
  const left = 120;
  const right = PAGE_W - 120;

  ctx.fillStyle = "#fbf8f2";
  ctx.fillRect(0, 0, PAGE_W, PAGE_H);
  ctx.textBaseline = "alphabetic";

  // running header
  ctx.fillStyle = INK_SOFT;
  ctx.font = `600 22px ${SERIF}`;
  ctx.fillText("RED HERRING PROSPECTUS", left, 110);
  ctx.textAlign = "right";
  ctx.fillText("SECTION III – INTRODUCTION", right, 110);
  ctx.textAlign = "left";
  ctx.fillStyle = RULE;
  ctx.fillRect(left, 128, right - left, 2);

  // title
  ctx.fillStyle = INK;
  ctx.font = `700 44px ${SERIF}`;
  ctx.textAlign = "center";
  ctx.fillText("SUMMARY FINANCIAL INFORMATION", PAGE_W / 2, 230);
  ctx.textAlign = "left";

  ctx.font = `28px ${SERIF}`;
  let y = wrap(
    ctx,
    "The following tables set forth the summary financial information derived from our Restated Consolidated Financial Information as at and for the Fiscals ended March 31, 2026, 2025 and 2024. The summary financial information presented below should be read in conjunction with the Restated Consolidated Financial Information, the notes thereto and “Management’s Discussion and Analysis of Financial Condition and Results of Operations”.",
    left,
    310,
    right - left,
    42,
  );

  // the statement
  y += 50;
  ctx.font = `700 30px ${SERIF}`;
  ctx.fillText("Restated Consolidated Statement of Profit and Loss", left, y);
  ctx.font = `italic 25px ${SERIF}`;
  ctx.textAlign = "right";
  ctx.fillText("(₹ in million)", right, y);
  ctx.textAlign = "left";
  y += 26;

  const cols = [right - 470, right - 250, right - 20]; // right edges of the three figures
  const rowH = 62;
  const top = y;
  ctx.fillStyle = "#ede6db";
  ctx.fillRect(left, top, right - left, rowH);
  ctx.fillStyle = INK;
  ctx.fillRect(left, top, right - left, 2.5);
  ctx.font = `700 26px ${SERIF}`;
  ctx.fillText("Particulars", left + 18, top + 41);
  ctx.textAlign = "right";
  ["Fiscal 2026", "Fiscal 2025", "Fiscal 2024"].forEach((h, k) => ctx.fillText(h, cols[k]!, top + 41));
  ctx.textAlign = "left";
  y = top + rowH;
  ctx.fillStyle = RULE;
  ctx.fillRect(left, y, right - left, 1.5);

  ROWS.forEach(([label, a, b, c, bold], k) => {
    const rowTop = y;
    ctx.fillStyle = INK;
    ctx.font = `${bold ? "700 " : ""}27px ${SERIF}`;
    ctx.fillText(label, left + 18, rowTop + 42);
    ctx.textAlign = "right";
    [a, b, c].forEach((v, j) => ctx.fillText(v, cols[j]!, rowTop + 42));
    ctx.textAlign = "left";
    const w = ctx.measureText(a).width;
    const cell: [number, number, number, number] = [cols[0]! - w - 14, rowTop + 10, cols[0]! + 12, rowTop + 56];
    if (k === 0) facts.push({ rect: cell, source: "RHP · p. 112", label: "Revenue from operations · FY2026", value: "₹4,812.36 mn" });
    if (k === 6)
      facts.push({
        rect: cell,
        source: "RHP · p. 112",
        label: "Profit for the year · FY2026",
        value: "₹778.47 mn",
        check: "1,046.58 − 268.11 = 778.47 ✓",
      });
    if (k === 7) facts.push({ rect: cell, source: "RHP · p. 112", label: "Basic EPS · FY2026", value: "₹13.62" });
    y += rowH;
    ctx.fillStyle = bold ? INK_SOFT : "#cfc6ba";
    ctx.fillRect(left, y, right - left, bold ? 1.6 : 1);
  });
  ctx.fillStyle = INK;
  ctx.fillRect(left, y, right - left, 2.5);

  // notes
  y += 52;
  ctx.font = `italic 23px ${SERIF}`;
  ctx.fillStyle = INK_SOFT;
  y = wrap(
    ctx,
    "Notes: (1) Earnings per share has been adjusted for the bonus issuance and sub-division of equity shares. (2) The figures above are restated and are not the same as the audited financial statements for the respective periods.",
    left,
    y,
    right - left,
    34,
  );

  // the offer terms, with the price band still blank
  y += 60;
  ctx.fillStyle = INK;
  ctx.font = `700 30px ${SERIF}`;
  ctx.fillText("Price Band", left, y);
  y += 48;
  ctx.font = `28px ${SERIF}`;
  const lead = "The Price Band for the Offer is ";
  ctx.fillText(lead, left, y);
  const bandX = left + ctx.measureText(lead).width;
  const band = "₹[●] to ₹[●]";
  ctx.font = `700 28px ${SERIF}`;
  ctx.fillText(band, bandX, y);
  const bandW = ctx.measureText(band).width;
  facts.push({
    rect: [bandX - 10, y - 32, bandX + bandW + 10, y + 12],
    source: "RHP · p. 114",
    label: "Price band",
    value: "[●] blank in the RHP",
    check: "Taken from the price-band ad instead",
  });
  ctx.font = `28px ${SERIF}`;
  ctx.fillText(" per Equity Share, to be decided by our", bandX + bandW, y);
  y += 42;
  y = wrap(
    ctx,
    "Company in consultation with the Book Running Lead Managers and advertised at least two Working Days prior to the Bid/Offer Opening Date in all editions of an English national daily newspaper and a Hindi national daily newspaper.",
    left,
    y,
    right - left,
    42,
  );

  // body text continues
  y += 40;
  ctx.fillStyle = INK;
  y = wrap(
    ctx,
    "For details of the risks in relation to our business, see “Risk Factors” beginning on page 26. Investors are advised to read the risk factors carefully before taking an investment decision in the Offer. For further details of the restated financial information, see “Financial Information” on page 327.",
    left,
    y,
    right - left,
    42,
  );

  // footer
  ctx.fillStyle = RULE;
  ctx.fillRect(left, PAGE_H - 150, right - left, 1.5);
  ctx.fillStyle = INK_SOFT;
  ctx.font = `24px ${SERIF}`;
  ctx.textAlign = "center";
  ctx.fillText("112", PAGE_W / 2, PAGE_H - 100);
  ctx.font = `italic 19px ${SERIF}`;
  ctx.fillStyle = "#9a9087";
  ctx.fillText("Illustrative sample · not real data", PAGE_W / 2, PAGE_H - 66);
  ctx.textAlign = "left";

  // order the tour down the page: revenue, profit, EPS, then the blank price band
  return { canvas, facts };
}
