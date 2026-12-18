// Figures from the single-page synthetic price notice in backend/app/devtools/packet.py.
// Each reading drives the printed row, lens target, citation and accessible description.
export const readings = [
  {
    label: "Price band",
    scan: { top: 211, width: 44 },
    value: "₹100 – ₹105",
    detail: "per equity share",
    quote: "PRICE BAND: 100.00 TO 105.00 PER EQUITY SHARE",
  },
  {
    label: "Minimum bid",
    scan: { top: 236.5, width: 46 },
    value: "140 shares",
    detail: "per lot",
    quote: "BIDS CAN BE MADE FOR A MINIMUM OF 140 EQUITY SHARES",
  },
  {
    label: "P/E at cap",
    scan: { top: 262, width: 76 },
    value: "21.00×",
    detail: "FY 2026 diluted EPS",
    quote: "P/E RATIO … AT THE UPPER END OF THE PRICE BAND IS 21.00 TIMES",
  },
] as const;

export const firstLine = 227;
export const step = 54;
export const valueX = 307;
export const sheet = { width: 440, height: 556, lens: 206 };
export const scan = { width: 1263, height: 630 };
