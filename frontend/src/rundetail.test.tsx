import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import type { Coverage, ExceptionRow, FieldDetail, FieldRow, FieldSpecInfo, RunRead } from "./api";
import RunDetail from "./pages/RunDetail";

const run: RunRead = {
  id: "11111111-2222-3333-4444-555555555555",
  status: "completed",
  thread_id: "t1",
  document_ids: ["d1"],
  manifest: {
    workflow_version: "workflow-0.2.0",
    review_required: true,
    extraction: { extraction_version: "extract-0.1.0" },
  } as unknown as RunRead["manifest"],
  error: null,
  created_at: "2026-12-15T10:00:00Z",
  updated_at: "2026-12-15T10:00:05Z",
  finished_at: "2026-12-15T10:00:05Z",
};

function field(over: Partial<FieldRow>): FieldRow {
  return {
    id: "f1",
    run_id: run.id,
    document_id: "d1",
    field_key: "fin.pat",
    role: "canonical",
    raw_value: "12.34",
    value_text: null,
    value_decimal: "12.3400000000",
    original_unit: "INR_crore",
    normalized_unit: "INR_crore",
    period: "FY2026",
    accounting_basis: null,
    evidence_id: "ev_1",
    method: "native_text",
    confidence: null,
    validation_status: "valid",
    entity: null,
    extractor: "rhp-0.1",
    period_start: null,
    period_end: null,
    period_months: null,
    original_value: null,
    value_date: null,
    page_number: 94,
    source_priority: 1,
    selected_candidate_id: "c1",
    details: null,
    ...over,
  };
}

const specs: FieldSpecInfo[] = [
  { key: "fin.pat", label: "Profit after tax", group: "financial" },
  { key: "rating.long_term", label: "Long-term rating", group: "rating" },
  { key: "policy.mainboard.rating_min", label: "Minimum rating (mainboard)", group: "policy" },
].map((s) => ({
  ...s,
  kind: "number",
  unit: "INR_crore",
  description: "",
  periodic: "flow",
  mandatory: false,
  if_missing: "informational",
  sources: [["rhp"]],
  entity_scoped: false,
  multi: false,
  section: "",
}));

const fields: FieldRow[] = [
  field({}),
  field({ id: "f2", field_key: "rating.long_term", raw_value: "BBB+", value_decimal: null, value_text: "BBB+", normalized_unit: null, period: null, page_number: 1 }),
  field({ id: "f3", field_key: "policy.mainboard.rating_min", raw_value: "BBB-", value_decimal: null, value_text: "BBB-", normalized_unit: null, period: null, validation_status: "needs_review", page_number: 5 }),
];

const exceptions: ExceptionRow[] = [
  { id: "x1", run_id: run.id, kind: "eps_anomaly", severity: "informational", status: "open", field_key: "fin.eps_basic", title: "Basic EPS differs from diluted EPS", detail: "FY2024 basic 60.00 vs diluted 12.00", evidence_ids: [], candidate_ids: ["c1", "c2"] },
  { id: "x2", run_id: run.id, kind: "missing_field", severity: "blocking", status: "open", field_key: "issue.price_band_high", title: "Missing: price band (upper)", detail: "No RHP uploaded", evidence_ids: [], candidate_ids: [] },
];

const coverage: Coverage = {
  mandatory_total: 54,
  mandatory_found: 52,
  missing: [{ key: "issue.price_band_high", label: "Price band (upper)", severity: "blocking" }],
  by_group: [{ group: "financial", total: 20, found: 20 }],
  candidates: 595,
  canonical: 472,
  needing_review: 20,
  open_exceptions: { blocking: 1, informational: 1 },
};

const detail: FieldDetail = {
  field: fields[0]!,
  selected: fields[0]!,
  supporting: [field({ id: "c9", role: "candidate", raw_value: "12.34", method: "ocr", confidence: 0.963, page_number: 2 })],
  competing: [field({ id: "c10", role: "candidate", raw_value: "12.30", value_decimal: "12.3000000000", page_number: 3 })],
  evidence: [],
};

function route(table: Record<string, unknown>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const path = url.replace(/\?.*$/, "");
      if (path in table) return Response.json(table[path]);
      return Response.json({ detail: `unexpected ${url}` }, { status: 404 });
    }),
  );
}

function show(overrides: Record<string, unknown> = {}) {
  route({
    [`/api/runs/${run.id}`]: run,
    [`/api/runs/${run.id}/fields`]: fields,
    [`/api/runs/${run.id}/exceptions`]: exceptions,
    [`/api/runs/${run.id}/coverage`]: coverage,
    [`/api/runs/${run.id}/self-check`]: [],
    "/api/catalog/fields": specs,
    "/api/documents": [],
    "/api/fields/f1": detail,
    ...overrides,
  });
  return render(
    <MemoryRouter initialEntries={[`/runs/${run.id}`]}>
      <Routes>
        <Route path="/runs/:runId" element={<RunDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("RunDetail", () => {
  it("runs calculations on request, keeps exact decimals and explains blocked results", async () => {
    const base = `/api/runs/${run.id}`;
    const metric = {
      id: "m1", metric_key: "financial.pat_growth", formula: "financial.pat_growth.v1",
      status: "computed", value: "1", exact_value: "1.0000000000000001", unit: "percent",
      warnings: [], validation_issues: [], revision: 1,
    };
    show({
      [`${base}/metrics`]: [],
      [`${base}/calculations`]: [
        metric,
        { ...metric, id: "m2", metric_key: "financial.revenue_growth", status: "blocked",
          exact_value: "989", validation_issues: [{ detail: "Choose comparison periods." }] },
      ],
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Calculations" }));
    const button = await screen.findByRole("button", { name: "Calculate metrics" });
    expect(fetch).not.toHaveBeenCalledWith(`${base}/calculations`, expect.anything());
    await user.click(button);
    expect(fetch).toHaveBeenCalledWith(`${base}/calculations`, { method: "POST", headers: { "X-Auris-Request": "1" } });
    expect(await screen.findByText("1.0000000000000001%")).toBeInTheDocument();
    expect(screen.getByText("Choose comparison periods.")).toBeInTheDocument();
    expect(screen.queryByText(/989/)).not.toBeInTheDocument();
  });

  it("explains the default-years note in plain words, and only on computed metrics", async () => {
    const base = {
      formula: "financial.pat_growth.v1", unit: "percent", validation_issues: [],
      warnings: ["default_period_selected"],
    };
    show({ [`/api/runs/${run.id}/metrics`]: [
      { ...base, id: "a", metric_key: "financial.revenue_growth", status: "computed", exact_value: "-4.76" },
      { ...base, id: "b", metric_key: "financial.ebitda_margin", status: "blocked", blocked_reason: "missing_input" },
    ] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Calculations" }));
    expect(await screen.findByText(/Years chosen by the default rule/)).toBeInTheDocument();
    expect(screen.getAllByText(/Years chosen by the default rule/)).toHaveLength(1);
    expect(screen.queryByText(/default_period_selected/)).not.toBeInTheDocument();
  });

  it("withholds stale values and keeps saved results if recalculation fails", async () => {
    const metric = {
      id: "m1", metric_key: "financial.pat_growth", formula: "financial.pat_growth.v1",
      status: "computed", exact_value: "0", unit: "percent", warnings: [], validation_issues: [],
    };
    show({ [`/api/runs/${run.id}/metrics`]: [
      { ...metric, id: "old", status: "stale", exact_value: "777" }, metric,
    ] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Calculations" }));
    expect(await screen.findByText("0%")).toBeInTheDocument();
    expect(screen.queryByText(/777/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Recalculate metrics" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("0%")).toBeInTheDocument();
  });

  it("tries another price without saving anything", async () => {
    show({
      [`/api/runs/${run.id}/metrics`]: [],
      [`/api/runs/${run.id}/what-if`]: {
        price: "700", floor: "665", cap: "700", mcap_min: "2000", blocked: null, saved: false,
        pe: { value: "78.83", status: "computed", blocking_reasons: [] },
        market_cap: { value: "4009.75", status: "computed", blocking_reasons: [] },
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Calculations" }));
    expect(await screen.findByText("78.83×")).toBeInTheDocument();
    expect(screen.getByText("₹4,009.75 crore")).toBeInTheDocument();
    expect(screen.getByText("Above")).toBeInTheDocument();
    expect(screen.getByText("Nothing is saved")).toBeInTheDocument();
  });

  it("shows what changed since first read, with the page and the effect on calculations", async () => {
    show({
      "/api/runs": [],
      [`/api/runs/${run.id}/compare`]: {
        changed: [{
          field_key: "anchor.allocation_price", label: "Anchor allocation price (INR)", entity: null, period: null,
          before: { value: "150", unit: "INR_per_share", document_id: "d1", filename: "anchor.pdf", page: 1, evidence_id: null },
          after: { value: "105", unit: "INR_per_share", document_id: "d1", filename: "anchor.pdf", page: 1, evidence_id: null },
        }],
        added: [], removed: [], unchanged: 194,
        metrics: [{ metric_key: "anchor.allocation_crore", unit: "INR_crore", before: null, after: "3.15" }],
      },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Compare" }));
    expect(await screen.findByText("Anchor allocation price (INR)")).toBeInTheDocument();
    expect(screen.getByText("₹ 150")).toBeInTheDocument();
    expect(screen.getByText("₹ 105")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "anchor.pdf · p.1" })).toHaveAttribute("href", "/documents/d1?page=1");
    expect(screen.getByText("Total anchor allocation")).toBeInTheDocument();
    expect(screen.getByText("₹3.15 crore")).toBeInTheDocument();
  });

  it("raises red flags with their pages, a question, and what could not be checked", async () => {
    const input = {
      field_key: "fin.pat", label: "Profit after tax", period: "FY2025", statement: "P&L", value: "70.000", unit: "INR_crore",
      needs_review: false, document_id: "doc-1", filename: "synthetic-rhp.pdf", page: 94, evidence_id: "ev-1",
    };
    const base = { severity: null, findings: [], question: null, reason: null, inputs: [], rule: "A stated threshold.", topic: "A topic" };
    show({
      [`/api/runs/${run.id}/red-flags`]: [
        { ...base, key: "cash", title: "Profit is not turning into cash", status: "flag", severity: "high",
          findings: ["FY2025: profit up, cash down."], question: "Where is the cash?", inputs: [input] },
        { ...base, key: "other", title: "Too much other income", topic: "Other income share", status: "clear" },
        { ...base, key: "stock", title: "Inventory build-up", status: "not_checked", reason: "Needs inventories." },
      ],
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Red flags" }));
    const card = await screen.findByRole("article", { name: "Profit is not turning into cash" });
    expect(within(card).getByText("Where is the cash?")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: /Profit after tax/ })).toHaveAttribute(
      "href", "/documents/doc-1?page=94&evidence=ev-1",
    );
    expect(within(card).getByText("P&L p.94")).toBeInTheDocument();
    expect(screen.getByText("Needs inventories.")).toBeInTheDocument();
    // A clear check is named neutrally, never by the problem it looked for.
    expect(screen.getByText("Other income share")).toBeInTheDocument();
    expect(screen.queryByText("Too much other income")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy the questions" }));
    expect(await navigator.clipboard.readText()).toContain("1. Where is the cash?");
  });

  it("shows which sums tie out, and asks for a look rather than calling a gap wrong", async () => {
    const input = {
      field_key: "fin.total_equity", label: "Total equity", period: "FY2025", statement: "Balance sheet",
      value: "25.000", unit: "INR_crore", needs_review: false, document_id: "doc-1",
      filename: "synthetic-rhp.pdf", page: 92, evidence_id: "ev-2",
    };
    const side = { period: "FY2025", period_name: "FY2025", inputs: [input] };
    show({
      [`/api/runs/${run.id}/self-check`]: [
        { key: "equity", title: "Total equity = share capital + other equity",
          results: [{ ...side, ok: false, printed: "25.00", worked: "18.00", difference: "7.00" }] },
        { key: "pat", title: "Profit after tax = profit before tax - tax", results: [] },
      ],
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Checks & coverage" }));
    const panel = await screen.findByRole("region", { name: "Self-check" });
    expect(within(panel).getByText("0 of 1 sums tie out")).toBeInTheDocument();
    expect(within(panel).getByText(/difference 7.00/)).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: "! FY2025" })).toHaveAttribute(
      "href", "/documents/doc-1?page=92&evidence=ev-2",
    );
    expect(within(panel).getByText("Not checked")).toBeInTheDocument();
  });

  it("hides the calculations tab on failed runs", async () => {
    show({ [`/api/runs/${run.id}`]: { ...run, status: "failed" } });
    await screen.findByRole("tab", { name: "Facts" });
    expect(screen.queryByRole("tab", { name: "Calculations" })).not.toBeInTheDocument();
  });

  it("summarises the run and says that nothing here is an approval", async () => {
    show();
    expect(await screen.findByText("472")).toBeInTheDocument(); // facts
    expect(screen.getByText("52/54")).toBeInTheDocument();
    expect(screen.getByText(/not an approval/)).toBeInTheDocument();
  });

  it("lists facts with readable values, periods and status", async () => {
    show();
    expect(await screen.findByText("₹ 12.34 crore")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Exceptions and compliance/ })).toHaveAttribute(
      "href", "/api/runs/11111111-2222-3333-4444-555555555555/exports/exceptions-compliance.xlsx",
    );
    expect(screen.getByRole("link", { name: /Audit package/ })).toHaveAttribute(
      "href", "/api/runs/11111111-2222-3333-4444-555555555555/exports/audit.zip",
    );
    expect(screen.getByText("FY2026")).toBeInTheDocument();
    expect(screen.getByText("BBB+")).toBeInTheDocument();
    expect(screen.getAllByText("Agreed")).toHaveLength(2);
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByText("3 of 3 facts")).toBeInTheDocument();
  });

  it("filters by group, by search text and to the ones that need review", async () => {
    show();
    const user = userEvent.setup();
    await screen.findByText("₹ 12.34 crore");
    await user.selectOptions(screen.getByLabelText("Group"), "rating");
    expect(screen.getByText("1 of 3 facts")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Group"), "all");
    await user.type(screen.getByLabelText("Search"), "profit");
    expect(screen.getByText("1 of 3 facts")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Search"));
    await user.click(screen.getByLabelText("Needs review only"));
    expect(screen.getByText("1 of 3 facts")).toBeInTheDocument();
    expect(screen.getByText("Minimum rating (mainboard)")).toBeInTheDocument();
  });

  it("opens a fact to compare the readings that agree and disagree", async () => {
    show();
    const user = userEvent.setup();
    await screen.findByText("₹ 12.34 crore");
    const row = screen.getByText("Profit after tax").closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "Sources" }));
    const panel = await screen.findByLabelText("Sources for Profit after tax");
    expect(within(panel).getByText("Chosen")).toBeInTheDocument();
    expect(within(panel).getByText("Agrees")).toBeInTheDocument();
    expect(within(panel).getByText("Disagrees")).toBeInTheDocument();
    expect(within(panel).getByText("OCR · 96.3%")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Hide sources" })).toHaveAttribute("aria-expanded", "true");
  });

  it("shows the most serious exceptions first", async () => {
    show();
    const user = userEvent.setup();
    await screen.findByText("₹ 12.34 crore");
    await user.click(screen.getByRole("tab", { name: "Exceptions" }));
    const titles = (await screen.findAllByRole("heading", { level: 3 })).map((h) => h.textContent);
    expect(titles).toEqual(["Missing: price band (upper)", "Basic EPS differs from diluted EPS"]);
    expect(screen.getByText("Blocking")).toBeInTheDocument();
  });

  it("shows coverage and names what is missing", async () => {
    show();
    const user = userEvent.setup();
    await screen.findByText("₹ 12.34 crore");
    await user.click(screen.getByRole("tab", { name: "Checks & coverage" }));
    expect(await screen.findByText("Missing mandatory fields")).toBeInTheDocument();
    expect(screen.getByText("Price band (upper)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("financial coverage")).toBeInTheDocument());
  });

  it("says so when the run cannot be loaded", async () => {
    route({});
    render(
      <MemoryRouter initialEntries={[`/runs/${run.id}`]}>
        <Routes>
          <Route path="/runs/:runId" element={<RunDetail />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText(/unexpected/)).toBeInTheDocument();
  });
});
