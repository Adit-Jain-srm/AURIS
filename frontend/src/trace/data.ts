// The single-page synthetic price notice from backend/app/devtools/packet.py, lines 5-17.
// `{n}` marks the phrase that source n was read from; `■` is the redacted address.
export const lines = [
  { n: 5, text: "Registered Office: 12 Lake Roa■", extra: true },
  { n: 6, text: "OUR PROMOTERS: ASHA RAO AND BIJU NAIR", extra: true },
  { n: 7, text: "INITIAL PUBLIC OFFER OF UP TO 1,000,000 EQUITY SHARES OF FACE VALUE OF 10 EACH", extra: true },
  { n: 8, text: "PRICE BAND: {0} PER EQUITY SHARE BEARING FACE VALUE OF 10 EACH." },
  { n: 9, text: "BIDS CAN BE MADE FOR A MINIMUM OF {1} OF FACE VALUE OF 10 EACH" },
  {
    n: 10,
    text: "THE PRICE TO EARNINGS (P/E RATIO) BASED ON DILUTED EPS FOR FISCAL 2026 FOR THE COMPANY AT THE UPPER END OF THE PRICE BAND IS {2}",
  },
  {
    n: 11,
    text: "TIMES AND AT THE LOWER END OF THE PRICE BAND IS 20.00 TIMES AS COMPARED TO THE AVERAGE INDUSTRY PEER GROUP P/E RATIO OF {3}.",
  },
  { n: 12, text: "WEIGHTED AVERAGE RETURN ON NET WORTH FOR LAST THREE FISCAL YEARS IS {4}" },
  { n: 13, text: "Offer for Sale 1,000,000 99.95* 1,000,000 104.95", minor: true },
  { n: 14, text: "Post-Offer market capitalization of the Company 5,000,000 500.00 5,000,000 525.00", minor: true },
  { n: 15, text: "ANCHOR INVESTOR BIDDING DATE : MONDAY, OCTOBER 12, 2026", minor: true },
  { n: 16, text: "BID/OFFER OPENS ON : {5}" },
  { n: 17, text: "BID/OFFER CLOSES ON : THURSDAY, OCTOBER 15, 2026", minor: true },
];

// Where each figure was read. `scan` places the highlight on /examples/notice.png.
export const sources = [
  { line: 8, phrase: "100.00 TO 105.00", scan: { top: 211, width: 44 }, quote: "PRICE BAND: 100.00 TO 105.00 PER EQUITY SHARE" },
  { line: 9, phrase: "140 EQUITY SHARES", scan: { top: 236.5, width: 46 }, quote: "BIDS CAN BE MADE FOR A MINIMUM OF 140 EQUITY SHARES" },
  { line: 10, phrase: "21.00", scan: { top: 262, width: 76 }, quote: "P/E RATIO … AT THE UPPER END OF THE PRICE BAND IS 21.00 TIMES" },
  { line: 11, phrase: "30.00 TIMES", scan: { top: 287.5, width: 78 }, quote: "AVERAGE INDUSTRY PEER GROUP P/E RATIO OF 30.00 TIMES" },
  {
    line: 12,
    phrase: "12.50%",
    scan: { top: 313, width: 46 },
    quote: "WEIGHTED AVERAGE RETURN ON NET WORTH FOR LAST THREE FISCAL YEARS IS 12.50%",
  },
  { line: 16, phrase: "TUESDAY, OCTOBER 13, 2026", scan: { top: 415, width: 28 }, quote: "BID/OFFER OPENS ON : TUESDAY, OCTOBER 13, 2026" },
] as const;

export interface Row {
  label: string;
  value: string;
  detail: string;
  /** Indexes into `sources`. More than one means the value is calculated. */
  from: readonly number[];
  formula?: string;
  /** False for values that should not count up from zero, such as dates. */
  count?: false;
}

export const rows: readonly Row[] = [
  { label: "Price band", value: "₹100 – ₹105", detail: "per equity share", from: [0] },
  { label: "Minimum bid", value: "140 shares", detail: "per lot", from: [1] },
  { label: "P/E at cap", value: "21.00×", detail: "FY 2026 diluted EPS", from: [2] },
  { label: "Peer group P/E", value: "30.00×", detail: "industry average", from: [3] },
  { label: "Return on net worth", value: "12.50%", detail: "three-year weighted average", from: [4] },
  { label: "Offer opens", value: "13 Oct 2026", detail: "a Tuesday", from: [5], count: false },
  {
    label: "Discount to peers",
    value: "30.0%",
    detail: "calculated from two cited figures",
    from: [2, 3],
    formula: "1 − 21.00 ÷ 30.00",
  },
];

export const scan = { width: 1263, height: 630 };
