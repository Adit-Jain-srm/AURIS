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
      url === "/api/runs" ? Response.json(runs) : Response.json({ detail: `unexpected ${url}` }, { status: 404 }),
    ),
  );
}

afterEach(() => vi.unstubAllGlobals());

function card(name: string): HTMLElement {
  return screen.getByRole("heading", { name }).closest("article")!;
}

describe("Reports", () => {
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
    // only completed runs can be exported
    expect(within(picker).getAllByRole("option")).toHaveLength(2);

    const xlsx = within(card("IPO Working (XLSX)")).getByRole("link", { name: /Download IPO Working/ });
    expect(xlsx).toHaveAttribute("href", "/api/runs/aaaaaaaa-0000/exports/ipo-working.xlsx");

    await userEvent.selectOptions(picker, "cccccccc-0000");
    expect(within(card("Draft IC Note (DOCX)")).getByRole("link", { name: /Download Draft IC Note/ })).toHaveAttribute(
      "href",
      "/api/runs/cccccccc-0000/exports/ic-note.docx",
    );
    for (const [name, filename] of [
      ["Exceptions and compliance", "exceptions-compliance.xlsx"],
      ["Audit package", "audit.zip"],
    ] as const) {
      const link = within(card(name)).getByRole("link", { name: `Download ${name}` });
      expect(link).toHaveAttribute("href", `/api/runs/cccccccc-0000/exports/${filename}`);
      expect(link).toHaveAttribute("download");
    }
    expect(screen.getByText(/not evaluated/)).toBeInTheDocument();
  });

  it("offers no download until a run has completed", async () => {
    serve([run("bbbbbbbb-0000", "running", null)]);
    render(
      <MemoryRouter>
        <Reports />
      </MemoryRouter>,
    );
    expect(await screen.findByText("No completed runs yet")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Download/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Download" })).toHaveLength(4);
    expect(within(card("IPO Working (XLSX)")).getByRole("button", { name: "Download" })).toBeDisabled();
  });
});
