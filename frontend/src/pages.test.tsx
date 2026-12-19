import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import type { DocumentDetail, DocumentRead, PageDetail, Stats } from "./api";
import Dashboard from "./pages/Dashboard";
import DocumentView from "./pages/DocumentView";
import Documents from "./pages/Documents";

const doc: DocumentRead = {
  id: "d1",
  filename: "synthetic_rhp.pdf",
  doc_type: "rhp",
  classification_method: "manual",
  classification_confidence: null,
  classification_reason: null,
  content_type: "application/pdf",
  size_bytes: 36455,
  sha256: "a".repeat(64),
  version_label: "v1",
  document_date: null,
  owner: null,
  confidentiality: "confidential",
  is_synthetic: true,
  page_count: 2,
  status: "extracted",
  status_detail: "1 native, 1 scanned (1 OCR'd) pages",
  extractor_version: "ingest-0.1.0",
  ingested_at: "2026-12-15T10:00:00Z",
  extracted_at: "2026-12-15T10:00:05Z",
};

const stats: Stats = {
  documents: 1,
  documents_by_status: { extracted: 1 },
  synthetic_documents: 1,
  pages: 2,
  scanned_pages: 1,
  pages_needing_ocr_review: 2,
  evidence: 9,
  runs: 0,
};

const detail: DocumentDetail = {
  ...doc,
  toc: [{ level: 1, title: "Section I", start_page: 1, end_page: 2 }],
  pages: [
    { page_number: 1, page_label: "i", width: 595, height: 842, kind: "native", char_count: 200, image_coverage: 0, section_path: ["Section I"], ocr_status: "not_needed", ocr_engine: null, redacted_regions: null },
    { page_number: 2, page_label: "1", width: 595, height: 842, kind: "scanned", char_count: 0, image_coverage: 1, section_path: null, ocr_status: "unavailable", ocr_engine: null, redacted_regions: null },
  ],
};

const scannedPage: PageDetail = {
  ...detail.pages[1]!,
  document_id: "d1",
  text: "",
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

afterEach(() => vi.unstubAllGlobals());

describe("Dashboard", () => {
  it("shows counts from the server and warns about scanned pages that were not read", async () => {
    route({ "/api/stats": stats, "/api/documents": [doc], "/api/runs": [] });
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Documents registered")).toBeInTheDocument();
    expect(screen.getByText("9")).toBeInTheDocument(); // evidence
    expect(await screen.findByText(/2 scanned page\(s\) could not be read by OCR/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "synthetic_rhp.pdf" })).toBeInTheDocument();
  });

  it("takes the analyst to a paused review ahead of newer completed work", async () => {
    route({
      "/api/stats": { ...stats, runs: 2 },
      "/api/documents": [doc],
      "/api/runs": [
        { id: "done", status: "completed", document_ids: ["d1"], created_at: doc.ingested_at },
        { id: "waiting", status: "interrupted", document_ids: ["d1"], created_at: doc.ingested_at },
      ],
    });
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("link", { name: "Review exceptions" })).toHaveAttribute(
      "href",
      "/runs/waiting",
    );
    expect(screen.getByRole("link", { name: /Open run done/ })).toHaveAttribute("href", "/runs/done");
    expect(screen.getByRole("link", { name: "View all documents" })).toHaveAttribute(
      "href",
      "/documents#register",
    );
  });

  it("offers a starting point without implying that an empty workspace has a review", async () => {
    route({
      "/api/stats": {
        ...stats,
        documents: 0,
        synthetic_documents: 0,
        evidence: 0,
        pages: 0,
        scanned_pages: 0,
        pages_needing_ocr_review: 0,
      },
      "/api/documents": [],
      "/api/runs": [],
    });
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents");
    expect(screen.getByText("No files to check")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Review exceptions" })).not.toBeInTheDocument();
  });

  it("includes unsupported documents in the file warning", async () => {
    route({
      "/api/stats": { ...stats, documents_by_status: { unsupported: 1 }, pages_needing_ocr_review: 0 },
      "/api/documents": [{ ...doc, status: "unsupported" }],
      "/api/runs": [],
    });
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/1 unsupported file/)).toBeInTheDocument();
    expect(screen.getByText("1 file issue")).toBeInTheDocument();
    expect(screen.queryByText("No file issues detected")).not.toBeInTheDocument();
  });

  it("shows an error with a retry when the server is down", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("offline");
      }),
    );
    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the AURIS server");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("Documents", () => {
  it("confirms an upload in place and resets only the file input", async () => {
    const user = userEvent.setup();
    route({ "/api/documents": [] });
    render(
      <MemoryRouter>
        <Documents />
      </MemoryRouter>,
    );
    const file = screen.getByLabelText(/File \(PDF recommended\)/);
    const submit = screen.getByRole("button", { name: "Upload and read" });
    const pdf = new File(["sample"], "notice.pdf", { type: "application/pdf" });
    await user.type(screen.getByLabelText("Version"), "June");
    await user.upload(file, pdf);
    expect(submit).toBeEnabled();
    // jsdom's native required-file check ignores user-event's simulated FileList.
    fireEvent.submit(submit.closest("form")!);
    expect(await screen.findByRole("button", { name: "Uploaded" })).toBe(submit);
    expect(submit).toBeDisabled();
    expect(file).toHaveValue("");
    expect(screen.getByLabelText("Version")).toHaveValue("June");
    await user.upload(file, pdf);
    expect(screen.getByRole("button", { name: "Upload and read" })).toBe(submit);
    expect(submit).toBeEnabled();
  });

  it("lists documents with a synthetic label, keeping the hash out of the way", async () => {
    route({ "/api/documents": [doc] });
    render(
      <MemoryRouter>
        <Documents />
      </MemoryRouter>,
    );
    const row = (await screen.findByRole("link", { name: "synthetic_rhp.pdf" })).closest("tr")!;
    expect(within(row).getByText("SYNTHETIC")).toBeInTheDocument();
    expect(within(row).queryByText("aaaaaaaa…aaaaaa")).not.toBeInTheDocument();
    expect(within(row).getByTitle(/SHA-256 a{64}/)).toBeInTheDocument();
    expect(within(row).getByText("Read")).toBeInTheDocument();
  });

  it("explains the empty state", async () => {
    route({ "/api/documents": [] });
    render(
      <MemoryRouter>
        <Documents />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Nothing registered yet")).toBeInTheDocument();
  });

  it("searches the registry and selects every readable file at once", async () => {
    const user = userEvent.setup();
    const word = { ...doc, id: "w", filename: "notes.docx", doc_type: "other", status: "unsupported" } as DocumentRead;
    const rating = { ...doc, id: "r", filename: "rating.pdf", doc_type: "rating_rationale" } as DocumentRead;
    route({ "/api/documents": [doc, word, rating] });
    render(
      <MemoryRouter>
        <Documents />
      </MemoryRouter>,
    );
    await screen.findByRole("link", { name: "synthetic_rhp.pdf" });
    await user.click(screen.getByRole("checkbox", { name: "Select all readable files" }));
    expect(screen.getByRole("checkbox", { name: "Select synthetic_rhp.pdf" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select rating.pdf" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select notes.docx" })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Start run" })).toBeEnabled();
    await user.type(screen.getByLabelText("Search documents"), "rating");
    expect(screen.getByText("1 of 3 files")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "synthetic_rhp.pdf" })).not.toBeInTheDocument();
  });

  it("disables run creation until a document is selected", async () => {
    route({ "/api/documents": [doc] });
    render(
      <MemoryRouter>
        <Documents />
      </MemoryRouter>,
    );
    await screen.findByRole("link", { name: "synthetic_rhp.pdf" });
    expect(screen.getByRole("button", { name: /Start run/ })).toBeDisabled();
  });
});

describe("DocumentView", () => {
  it("previews the matching source on focus and only selects it on activation", async () => {
    const user = userEvent.setup();
    const region = {
      id: "ev1",
      text: "Price band",
      bbox: [12, 22, 100, 36],
      page_number: 2,
      document_id: "d1",
      method: "native_text",
      document_sha256: doc.sha256,
      confidence: 1,
      created_at: doc.ingested_at,
    };
    route({
      "/api/documents/d1": detail,
      "/api/documents/d1/pages/2": { ...scannedPage, evidence: [region] },
    });
    const { container } = render(
      <MemoryRouter initialEntries={["/documents/d1?page=2"]}>
        <Routes>
          <Route path="/documents/:documentId" element={<DocumentView />} />
        </Routes>
      </MemoryRouter>,
    );
    const source = await screen.findByRole("button", { name: "Price band" });
    fireEvent.focus(source);
    expect(container.querySelector(".box-preview")).toHaveAttribute("title", "Price band");
    expect(source).toHaveAttribute("aria-pressed", "false");
    fireEvent.blur(source);
    expect(container.querySelector(".box-preview")).toBeNull();
    await user.click(source);
    expect(source).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Selected evidence")).toBeInTheDocument();
  });

  it("says an unread scanned page is unknown rather than showing guessed values", async () => {
    route({ "/api/documents/d1": detail, "/api/documents/d1/pages/2": scannedPage });
    render(
      <MemoryRouter initialEntries={["/documents/d1?page=2"]}>
        <Routes>
          <Route path="/documents/:documentId" element={<DocumentView />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Page 2 of 2/)).toBeInTheDocument();
    expect(await screen.findByText(/has not been read, so its values are/)).toBeInTheDocument();
    expect(screen.getByText(/printed “1”/)).toBeInTheDocument();
  });
});
