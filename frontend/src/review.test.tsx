import { IdentityContext } from "./Session";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Comparison, FieldRow, NarrativeState, ReviewQueue, RunRead, SignOffStatus } from "./api";
import Review from "./pages/Review";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { ReviewDrafts, useDraftBook } from "./useReviewDraft";

const run: RunRead = {
  id: "11111111-2222-3333-4444-555555555555",
  status: "interrupted",
  thread_id: "run:11111111-2222-3333-4444-555555555555",
  document_ids: ["d1"],
  manifest: null,
  error: null,
  created_at: "2026-12-15T10:00:00Z",
  updated_at: "2026-12-15T10:00:05Z",
  finished_at: null,
};
const base = `/api/runs/${run.id}`;

const current: FieldRow = {
  id: "f1", run_id: run.id, document_id: "d1", field_key: "issue.price_band_high", role: "canonical",
  raw_value: "105", value_text: null, value_decimal: "105.0000000000", original_unit: "INR_per_share",
  normalized_unit: "INR_per_share", period: null, accounting_basis: null, evidence_id: "ev_1", method: "native_text",
  confidence: null, validation_status: "needs_review", entity: null, extractor: "ad-0.1", period_start: null,
  period_end: null, period_months: null, original_value: "105", value_date: null, page_number: 1, source_priority: 1,
  selected_candidate_id: null, details: null,
};

const conflict = {
  id: "x1", run_id: run.id, kind: "source_conflict", severity: "critical" as const, status: "open" as const,
  field_key: "issue.price_band_high", title: "Upper band disagrees", detail: "RHP says 105, the ad says 104.",
  evidence_ids: ["ev_1"], candidate_ids: [], details: null, created_at: run.created_at, resolved_at: null,
};

const queue: ReviewQueue = {
  run_id: run.id,
  run_status: "interrupted",
  gates: [{ category: "material_conflict", exception_id: "x1", kind: "source_conflict", severity: "critical",
    field_key: "issue.price_band_high", rule_id: null, title: "Upper band disagrees" }],
  counts: { status: { open: 1 }, severity: { critical: 1 }, gate: { material_conflict: 1 } },
  items: [{ exception: conflict, gate: "material_conflict", current_field_id: "f1", events: [] }],
};

const comparison: Comparison = {
  exception: conflict,
  current: [current],
  history: [current],
  candidates: [{ ...current, id: "c2", role: "candidate", raw_value: "104", value_decimal: "104.0000000000" }],
  evidence: [{ id: "ev_1", document_id: "d1", document_sha256: "a", page_number: 1, bbox: [0, 0, 1, 1],
    text: "PRICE BAND ₹100 TO ₹105", method: "native_text", confidence: null, created_at: run.created_at }],
  events: [],
  policy_test: null,
};

const signoff: SignOffStatus = {
  decision_version: "mock",
  run_id: run.id, content_hash: "abcdef0123456789", maker: null, checker: null, release: null, history: [],
  submit_blockers: ["the workflow is interrupted; it must complete its review gate"],
  release_blockers: ["release is blocked until an authorised checker approves"],
  can_submit: false, can_release: false, approval_valid: false, authorized_approvers_configured: true,
  policies: [
    { rule_id: "R05", criterion: "Bank holding below 1%", outcome: "fail", source: "reviewer", actor: "a", pending: false, failed: true },
    { rule_id: "R07", criterion: "Stop-loss", outcome: "manual_review", source: "engine", actor: null, pending: true, failed: false },
  ],
  pending_policies: ["R07"], failed_policies: ["R05"],
};

const narrative: NarrativeState = {
  enabled: true,
  provider: "replay:narrative.json",
  reason: null,
  label: "AI-generated analysis — subject to analyst review",
  headings: { business: "Business Overview", financial: "Financial Analysis" },
  sections: [
    {
      id: "n1", section_key: "business", revision: 1, status: "draft", provider: "replay:narrative.json", model: null,
      prompt_version: "narrative-1.0", requested_by: "maker@bank", reviewed_by: null, review_rationale: null,
      reviewed_at: null, stale_reason: null, created_at: "2026-12-15T11:00:00Z",
      paragraphs: [
        { text: "The price band is ₹ 100 to ₹ 105 per share.", citations: ["F1", "F2"] },
        { text: "The upper band sets the amount blocked.", citations: ["F2"], risk_flag: true },
      ],
      rejected: [{ kind: "paragraphs", text: "We recommend subscribing.", reasons: ["recommendation or judgement language: recommend"] }],
      sources: {
        F1: { type: "field", key: "issue.price_band_low", citation: "rhp.pdf p.142" },
        F2: { type: "field", key: "issue.price_band_high", citation: "rhp.pdf p.143" },
      },
    },
  ],
};

const posted: { url: string; body: unknown }[] = [];

const event = {
  id: "e9", run_id: run.id, exception_id: null, actor: "analyst@example", action: "comment",
  target_type: "run", target_id: run.id, before: null, after: null, rationale: "checked the cover page",
  created_at: "2026-12-15T11:00:00Z",
};

function route(
  readings: Comparison = comparison,
  items: ReviewQueue = queue,
  events: unknown[] = [],
  chain: unknown = { valid: true, total: 0, chained: 0, unchained: 0, head: null, problems: [] },
) {
  posted.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = url.replace(/\?.*$/, "");
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        posted.push({ url: path, body });
        if (path === `${base}/review/facts`) {
          return Response.json({
            event: { id: "e1", run_id: run.id, exception_id: "x1", actor: body.actor, action: body.action,
              target_type: "extracted_field", target_id: "f1", before: null, after: null, rationale: body.rationale,
              created_at: "2026-12-15T11:00:00Z" },
            field: { ...current, id: "f2" },
            verification: { status: "valid", issues: [] },
            exception: { ...conflict, status: "resolved" },
            propagation: { id: "p1", trigger_event_id: "e1", changed_fields: ["issue.price_band_high"], created_at: "",
              effects: { metrics: { affected: ["a"], changed: ["a", "b"] }, policies: { affected: ["R02"], changed: ["R02"] },
                sections: { affected: ["s"], changed: ["s"] }, sign_offs_invalidated: [] } },
          }, { status: 201 });
        }
        if (path === `${base}/narrative/business/accept`) {
          const accepted = { ...narrative.sections[0]!, status: "accepted" as const, reviewed_by: body.actor, review_rationale: body.rationale };
          return Response.json({ ...narrative, sections: [accepted] });
        }
        return Response.json({ detail: `unexpected POST ${url}` }, { status: 404 });
      }
      const table: Record<string, unknown> = {
        [`${base}/review/queue`]: items,
        [`${base}/review/exceptions/x1`]: readings,
        [`${base}/review/evidence`]: comparison.evidence,
                [`${base}/signoff`]: signoff,
        [`${base}/review/events`]: events,
        [`${base}/review/audit-chain`]: chain,
        [`${base}/narrative`]: narrative,
        [`${base}/lineage`]: { run_id: run.id, focus: null, nodes: [], edges: [] },
        [`${base}/checkpoint`]: { thread_id: run.thread_id, checkpoint_id: "c", next: ["await_review"], checkpoints: 12, review_rounds: 0, durable: true },
      };
      if (path in table) return Response.json(table[path]);
      return Response.json({ detail: `unexpected ${url}` }, { status: 404 });
    }),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

function Source() {
  const go = useNavigate();
  return <button onClick={() => go(-1)}>Back</button>;
}

function Workspace({ actor = "maker@bank", reviewer = false }: { actor?: string; reviewer?: boolean }) {
  return (
    <MemoryRouter initialEntries={[`/runs/${run.id}`]}>
      <IdentityContext value={{ actor, version: "staff:0", role: reviewer ? "reviewer" : "analyst", evaluation: false, guest: false, expires: 2000000000 }}>
      <ReviewDrafts value={useDraftBook()}>
        <Routes>
          <Route path="/runs/:runId" element={<Review run={run} specs={new Map()} onRunChanged={() => undefined} />} />
          <Route path="/documents/:documentId" element={<Source />} />
        </Routes>
      </ReviewDrafts>
      </IdentityContext>
    </MemoryRouter>
  );
}

describe("Review", () => {
  it("returns from the original page to the same private draft, then clears it on success", async () => {
    route();
    const user = userEvent.setup();
    const { rerender } = render(<Workspace actor="Analyst" />);
    await user.click(await screen.findByRole("button", { name: /Upper band disagrees/ }));
    const panel = await screen.findByRole("region", { name: "Evidence comparison" });
    await user.click(within(panel).getByLabelText("Correct"));
    await user.type(within(panel).getByLabelText("Value"), "103");
    await user.type(within(panel).getByLabelText(/Rationale/), "private note");
    const link = within(panel).getByRole("link", { name: /Inspect source/ });
    expect(link).toHaveAttribute("href", "/documents/d1?page=1&evidence=ev_1");
    await user.click(link);
    await user.click(screen.getByRole("button", { name: "Back" }));
    const returned = await screen.findByRole("region", { name: "Evidence comparison" });
    expect(within(returned).getByLabelText("Value")).toHaveValue("103");
    expect(within(returned).getByLabelText(/Rationale/)).toHaveValue("private note");
    expect(JSON.stringify([localStorage, sessionStorage])).not.toContain("private note");
    rerender(<Workspace actor="Second reviewer" />);
    expect(within(returned).getByLabelText(/Rationale/)).toHaveValue("");
    await user.type(within(returned).getByLabelText(/Rationale/), "separate draft");
    rerender(<Workspace actor="Analyst" />);
    await user.click(within(returned).getByRole("button", { name: "Record decision" }));
    expect(await screen.findByText(/Recorded\./)).toBeInTheDocument();
    expect(within(returned).getByLabelText(/Rationale/)).toHaveValue("");
    expect(posted[0]?.body).toMatchObject({ action: "correct", value: "103", rationale: "private note" });
  });

  it("does not apply an unfinished decision to a field replaced while reading the source", async () => {
    const readings = { ...comparison };
    route(readings);
    const user = userEvent.setup();
    render(<Workspace />);
    await user.click(await screen.findByRole("button", { name: /Upper band disagrees/ }));
    const panel = await screen.findByRole("region", { name: "Evidence comparison" });
    await user.type(within(panel).getByLabelText(/Rationale/), "for the old value");
    await user.click(within(panel).getByRole("link", { name: /Inspect source/ }));
    readings.current = [{ ...current, id: "replacement" }];
    await user.click(screen.getByRole("button", { name: "Back" }));
    const returned = await screen.findByRole("region", { name: "Evidence comparison" });
    expect(within(returned).getByLabelText(/Rationale/)).toHaveValue("");
    expect(posted).toHaveLength(0);
  });

  it("confirms the queue's matching year even when another year is listed first", async () => {
    const years = [{ ...current, id: "f2", period: "FY2025" }, { ...current, period: "FY2026" }];
    route({ ...comparison, current: years, history: years });
    const user = userEvent.setup();
    render(<Workspace />);
    await user.click(await screen.findByRole("button", { name: /Upper band disagrees/ }));
    const panel = await screen.findByRole("region", { name: "Evidence comparison" });
    expect(within(panel).getByLabelText("Fact to review")).toHaveValue("f1");
    await user.type(within(panel).getByLabelText(/Rationale/), "checked the year");
    await user.click(within(panel).getByRole("button", { name: "Record decision" }));
    expect(posted[0]?.body).toMatchObject({ action: "confirm", field_id: "f1" });
  });

  it("can cite a region from the run when the missing fact has no suggestions", async () => {
    route({ ...comparison, current: [], candidates: [], history: [], evidence: [] },
      { ...queue, items: [{ ...queue.items[0]!, current_field_id: null }] });
    const user = userEvent.setup();
    render(<Workspace />);
    await user.click(await screen.findByRole("button", { name: /Upper band disagrees/ }));
    const panel = await screen.findByRole("region", { name: "Evidence comparison" });
    await user.type(within(panel).getByLabelText(/Find a source/), "price band");
    await user.click(within(panel).getByRole("button", { name: "Search evidence" }));
    await within(panel).findByAltText("Source region on page 1");
    await user.selectOptions(within(panel).getByLabelText(/Cite source region/), "ev_1");
    await user.type(within(panel).getByLabelText("Value"), "105");
    await user.type(within(panel).getByLabelText(/Rationale/), "found the price");
    await user.click(within(panel).getByRole("button", { name: "Record decision" }));
    expect(posted[0]?.body).toMatchObject({ action: "correct", field_id: null, evidence_id: "ev_1", value: "105" });
  });

  it("shows the paused workflow, the queue and every policy outcome, pending and failed included", async () => {
    route();
    render(<Workspace />);
    expect(await screen.findByText(/paused for review/i)).toBeInTheDocument();
    expect(await screen.findByText(/survives a restart/)).toBeInTheDocument();
    const items = await screen.findByRole("list", { name: "Queue items" });
    expect(within(items).getByText("Upper band disagrees")).toBeInTheDocument();
    expect(within(items).getByText(/Material conflict/)).toBeInTheDocument();
    const outcomes = await screen.findByRole("table", { name: "Policy outcomes" });
    expect(within(outcomes).getByText("Pending")).toBeInTheDocument();
    expect(within(outcomes).getByText("fail")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Release" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve as checker" })).not.toBeInTheDocument();
  });

  it("says the decision history is intact when its hash chain checks out", async () => {
    route(comparison, queue, [event], {
      valid: true, total: 1, chained: 1, unchained: 0, head: "3f9a1c0b7e22d4a1", problems: [],
    });
    render(<Workspace />);
    expect(await screen.findByText(/Audit trail intact: 1 decision linked by hash \(head 3f9a1c0b7e22/)).toBeInTheDocument();
  });

  it("warns when the decision history no longer matches its hashes", async () => {
    route(comparison, queue, [event], {
      valid: false, total: 1, chained: 1, unchained: 0, head: null,
      problems: ["event 1 was changed: its hash does not match its content"],
    });
    render(<Workspace />);
    expect(await screen.findByText(/Audit trail broken: event 1 was changed/)).toBeInTheDocument();
  });

  it("only offers checker controls to a configured reviewer", async () => {
    route();
    render(<Workspace reviewer actor="checker@bank" />);
    expect(await screen.findByRole("button", { name: "Release" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Submit as maker" })).not.toBeInTheDocument();
  });

  it("shows AI analysis with its label, sources and refused text, and records an accept with a rationale", async () => {
    route();
    const user = userEvent.setup();
    render(<Workspace />);
    const panel = await screen.findByRole("region", { name: "AI-generated analysis" });
    expect(within(panel).getByText(/subject to analyst review/)).toBeInTheDocument();
    expect(within(panel).getByText(/recommendation and approval are never generated/)).toBeInTheDocument();
    expect(await within(panel).findByText("The price band is ₹ 100 to ₹ 105 per share.")).toBeInTheDocument();
    expect(within(panel).getByText(/F1: rhp.pdf p.142; F2: rhp.pdf p.143/)).toBeInTheDocument();
    expect(within(panel).getByText(/Refused by the checks \(1\)/)).toBeInTheDocument();

    await user.click(within(panel).getByRole("button", { name: "Accept" }));
    expect(await within(panel).findByText(/rationale is required/i)).toBeInTheDocument();
    expect(posted).toHaveLength(0);
    await user.type(within(panel).getByLabelText(/Review rationale/), "matches the RHP");
    await user.click(within(panel).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      url: `${base}/narrative/business/accept`,
      body: { actor: "maker@bank", rationale: "matches the RHP", section_id: "n1" },
    });
  });

  it("refuses a decision without a rationale, then records one against the exception", async () => {
    route();
    const user = userEvent.setup();
    render(<Workspace />);
    await user.click(await screen.findByRole("button", { name: /Upper band disagrees/ }));
    const panel = await screen.findByRole("region", { name: "Evidence comparison" });
    expect(within(panel).getByText("104")).toBeInTheDocument(); // the competing reading is shown
    expect(within(panel).getByAltText("Source region on page 1")).toBeInTheDocument();

    await user.click(within(panel).getByRole("button", { name: "Record decision" }));
    expect(await within(panel).findByText(/rationale is required/i)).toBeInTheDocument();
    expect(posted).toHaveLength(0);

    await user.type(within(panel).getByLabelText(/Rationale/), "the ad is the later document");
    await user.click(within(panel).getByRole("button", { name: "Record decision" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.body).toMatchObject({
      actor: "maker@bank",
      action: "confirm",
      field_id: "f1",
      exception_id: "x1",
      rationale: "the ad is the later document",
    });
    expect(await screen.findByText(/Recomputed: 2 metric/)).toBeInTheDocument();
  });
});
