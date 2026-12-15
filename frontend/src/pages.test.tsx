import { render, screen, within } from "@testing-library/react";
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
    route({ "/api/stats": stats, "/api/documents": [doc] });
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

  it("shows an error with a retry when the server is down", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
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
  it("lists documents with a synthetic label and a shortened hash", async () => {
    route({ "/api/documents": [doc] });
    render(
      <MemoryRouter>
        <Documents />
      </MemoryRouter>,
    );
    const row = (await screen.findByRole("link", { name: "synthetic_rhp.pdf" })).closest("tr")!;
    expect(within(row).getByText("SYNTHETIC")).toBeInTheDocument();
    expect(within(row).getByText("aaaaaaaa…aaaaaa")).toBeInTheDocument();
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
