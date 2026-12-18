import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import type { RunRead } from "./api";
import Reports from "./pages/Reports";

function run(id: string, status: RunRead["status"], finished: string | null): RunRead {
  return {
    id,
    status,
    thread_id: id,
    document_ids: ["d1", "d2"],
    manifest: null,
    error: null,
    created_at: "2026-12-15T10:00:00Z",
    updated_at: "2026-12-15T10:00:00Z",
    finished_at: finished,
  };
}

function serve(runs: RunRead[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url === "/api/runs"
        ? Response.json(runs)
        : Response.json({ detail: `unexpected ${url}` }, { status: 404 }),
    ),
  );
}

afterEach(() => vi.unstubAllGlobals());

function card(name: string): HTMLElement {
  return screen.getByRole("heading", { name }).closest("article")!;
}

describe("Reports", () => {
  it("honours a pinned run and never substitutes another export if it disappears", async () => {
    const first = run("a", "completed", null);
    serve([first, run("b", "interrupted", null)]);
    const show = () => render(<MemoryRouter initialEntries={["/reports?run=b"]}><Reports /></MemoryRouter>);
    const view = show();
    expect(await screen.findByRole("link", { name: "Download Audit package" })).toHaveAttribute(
      "href", "/api/runs/b/exports/audit.zip",
    );
    view.unmount();
    serve([first]);
    show();
    expect(await screen.findByRole("option", { name: /Run unavailable/ })).toBeDisabled();
    expect(screen.queryByRole("link", { name: /Download/ })).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox"), "a");
    expect(screen.getByRole("link", { name: "Download Audit package" })).toHaveAttribute(
      "href", "/api/runs/a/exports/audit.zip",
    );
  });

  it("links every download to the selected completed run", async () => {
    serve([
      run("aaaaaaaa-0000", "completed", "2026-12-15T11:00:00Z"),
      run("bbbbbbbb-0000", "running", null),
      run("cccccccc-0000", "completed", "2026-12-14T11:00:00Z"),
    ]);
    render(
      <MemoryRouter>
        <Reports />
      </MemoryRouter>,
    );
    const picker = await screen.findByRole("combobox", { name: "Run to export" });
    // running workflows cannot export drafts yet
    expect(within(picker).getAllByRole("option")).toHaveLength(2);

    const xlsx = within(card("IPO Working (XLSX)")).getByRole("link", { name: /Download IPO Working/ });
    expect(xlsx).toHaveAttribute("href", "/api/runs/aaaaaaaa-0000/exports/ipo-working.xlsx");

    await userEvent.selectOptions(picker, "cccccccc-0000");
    expect(
      within(card("Draft IC Note (DOCX)")).getByRole("link", { name: /Download Draft IC Note/ }),
    ).toHaveAttribute("href", "/api/runs/cccccccc-0000/exports/ic-note.docx");
    for (const [name, filename] of [
      ["Draft IC Note (PDF)", "ic-note.pdf"],
      ["Exceptions and compliance", "exceptions-compliance.xlsx"],
      ["Audit package", "audit.zip"],
    ] as const) {
      const link = within(card(name)).getByRole("link", { name: `Download ${name}` });
      expect(link).toHaveAttribute("href", `/api/runs/cccccccc-0000/exports/${filename}`);
      expect(link).toHaveAttribute("download");
    }
    expect(screen.getByText(/not evaluated/)).toBeInTheDocument();
  });

  it("offers draft reports for review without presenting them as released", async () => {
    serve([run("abcd1234", "interrupted", null)]);
    render(
      <MemoryRouter>
        <Reports />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("option", { name: /Paused for review/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Download Audit/ })).toHaveAttribute(
      "href",
      "/api/runs/abcd1234/exports/audit.zip",
    );
    expect(screen.queryByRole("link", { name: /release/i })).not.toBeInTheDocument();
  });

  it("offers no download while a run is still processing", async () => {
    serve([run("bbbbbbbb-0000", "running", null)]);
    render(
      <MemoryRouter>
        <Reports />
      </MemoryRouter>,
    );
    expect(await screen.findByText("No completed runs yet")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Download/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Download" })).toHaveLength(5);
    expect(within(card("IPO Working (XLSX)")).getByRole("button", { name: "Download" })).toBeDisabled();
  });
});
