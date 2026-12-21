import { useCanIngest } from "../Session";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { CloudUpload, Search, Upload } from "lucide-react";
import FileMark from "../workbench/FileMark";
import FeedbackButton from "../FeedbackButton";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError, type Confidentiality, type DocumentType } from "../api";
import {
  DocTypeLabel,
  EmptyState,
  ErrorNote,
  Loading,
  PageHeader,
  StatusBadge,
  SyntheticBadge,
} from "../components";
import { DOC_TYPE_LABELS, formatBytes, formatDateTime, isBusy } from "../format";
import { useLoad } from "../hooks";

const CONFIDENTIALITY: Confidentiality[] = ["public", "internal", "confidential", "restricted"];

function UploadForm({ onUploaded }: { onUploaded: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState<DocumentType | "">("");
  const [version, setVersion] = useState("");
  const [date, setDate] = useState("");
  const [owner, setOwner] = useState("");
  const [confidentiality, setConfidentiality] = useState<Confidentiality>("confidential");
  const [synthetic, setSynthetic] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicateId, setDuplicateId] = useState<string | null>(null);
  const [uploaded, setUploaded] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setUploaded("");
    setError(null);
    setDuplicateId(null);
    try {
      await api.upload(file, {
        doc_type: docType,
        version_label: version,
        document_date: date,
        owner,
        confidentiality,
        is_synthetic: synthetic,
      });
      setUploaded(file.name);
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      onUploaded();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const detail = e.detail as { document_id?: string } | null;
        setDuplicateId(detail?.document_id ?? null);
      }
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card upload-sheet" onSubmit={submit}>
      <label className="file-input">
        {file ? (
          <FileMark name={file.name} />
        ) : (
          <CloudUpload aria-hidden="true" size={34} strokeWidth={1.6} />
        )}
        <span className="file-copy">
          <strong>{file ? file.name : "Choose a file or drop it here"}</strong>
          <span>{file ? formatBytes(file.size) + " · Change file" : "PDF, XLSX, DOCX or PPTX · scanned pages are read too"}</span>
        </span>
        <input
          aria-label="File (PDF recommended)"
          type="file"
          ref={fileInput}
          accept=".pdf,.xlsx,.docx,.pptx,.csv,.json,.png,.jpg,.jpeg"
          disabled={busy}
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            setUploaded("");
            setError(null);
            setDuplicateId(null);
          }}
          required
        />
      </label>
      <div className="upload-row">
        <label>
          Document type
          <select value={docType} onChange={(e) => setDocType(e.target.value as DocumentType | "")}>
            <option value="">Suggest automatically</option>
            {Object.entries(DOC_TYPE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Confidentiality
          <select
            value={confidentiality}
            onChange={(e) => setConfidentiality(e.target.value as Confidentiality)}
          >
            {CONFIDENTIALITY.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <FeedbackButton
          className="btn-primary upload-go"
          type="submit"
          icon={Upload}
          disabled={!file || busy}
          state={busy ? "pending" : uploaded ? "success" : "ready"}
          label="Upload and read"
          pending="Uploading…"
          success="Uploaded"
        />
      </div>
      <details className="upload-more">
        <summary>More details (optional)</summary>
        <div className="upload-more-fields">
          <label>
            Version
            <input
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="e.g. RHP v2"
              maxLength={64}
            />
          </label>
          <label>
            Document date
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label>
            Owner
            <input
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
              placeholder="Team or person"
              maxLength={128}
            />
          </label>
          <label className="check">
            <input type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} />
            Synthetic test data, not a real document
          </label>
        </div>
      </details>
      {error && (
        <div className="span-2">
          <ErrorNote message={error} />
          {duplicateId && <Link to={`/documents/${duplicateId}`}>Open the existing copy</Link>}
        </div>
      )}
      {uploaded && (
        <p role="status" className="upload-success">
          {uploaded} registered. <a href="#register">Check reading status</a>
        </p>
      )}
    </form>
  );
}

export default function Documents() {
  const canIngest = useCanIngest();
  const docs = useLoad(api.documents, [], (list) => list.some((d) => isBusy(d.status)));
  const navigate = useNavigate();
  const { hash } = useLocation();
  const registryReady = !!docs.data;
  useEffect(() => {
    if (registryReady && hash === "#register") document.getElementById("register")?.scrollIntoView?.();
  }, [hash, registryReady]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const shown = (docs.data ?? []).filter(
    (d) =>
      !needle ||
      d.filename.toLowerCase().includes(needle) ||
      (DOC_TYPE_LABELS[d.doc_type] ?? d.doc_type ?? "").toLowerCase().includes(needle),
  );
  // Only files AURIS has read can feed a run.
  const readable = shown.filter((d) => d.status === "extracted");
  const allPicked = readable.length > 0 && readable.every((d) => selected.has(d.id));
  function pickAll() {
    setSelected((prev) => {
      const next = new Set(prev);
      for (const d of readable) {
        if (allPicked) next.delete(d.id);
        else next.add(d.id);
      }
      return next;
    });
  }
  const [starting, setStarting] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }

  async function startRun() {
    if (starting) return;
    setStarting(true);
    setRunError(null);
    try {
      const run = await api.createRun([...selected]);
      navigate(`/runs/${run.id}`);
    } catch (e) {
      setStarting(false);
      setRunError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <>
      <PageHeader
        title="Documents"
        subtitle={
          !canIngest
            ? "Open a file to inspect the evidence used in the appraisal."
            : "Add an offer packet, then select the source files to appraise together."
        }
      />
      {canIngest && <UploadForm onUploaded={docs.reload} />}

      <section id="register">
        <div className="row-between registry-head">
          <h2>Document registry</h2>
          {canIngest && <span className="registry-hint">Tick the files of one IPO, then start a run</span>}
        </div>
        <div className="registry-tools">
          <label className="facts-search">
            <Search size={16} aria-hidden="true" />
            <span className="visually-hidden">Search documents</span>
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by file name or type" />
          </label>
          {docs.data && (
            <span className="facts-count">
              {shown.length} of {docs.data.length} files
            </span>
          )}
        </div>
        {runError && <ErrorNote message={runError} />}
        {canIngest && (
          <div className={`run-bar${selected.size ? " show" : ""}`}>
            <span>
              <strong>{selected.size}</strong> {selected.size === 1 ? "file" : "files"} selected
            </span>
            <button aria-busy={starting} className="btn btn-primary" disabled={starting || selected.size === 0} onClick={startRun}>
              {starting ? "Starting…" : "Start run"}
            </button>
          </div>
        )}
        {docs.error && <ErrorNote message={docs.error} onRetry={docs.reload} />}
        {!docs.data && !docs.error && <Loading what="documents" />}
        {docs.data?.length === 0 && (
          <EmptyState title="Nothing registered yet">
            {canIngest ? "Upload a file above. Scanned pages are detected and read automatically."
              : "Documents will appear here after an analyst uploads them."}
          </EmptyState>
        )}
        {docs.data && docs.data.length > 0 && (
          <div className="table-wrap" role="region" aria-label="Document registry" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  {canIngest && (
                    <th aria-label="Select">
                      <label className="select-doc" title="Select every readable file shown">
                        <input
                          type="checkbox"
                          aria-label="Select all readable files"
                          checked={allPicked}
                          disabled={starting || readable.length === 0}
                          onChange={pickAll}
                        />
                      </label>
                    </th>
                  )}
                  <th>Document</th>
                  <th>Status</th>
                  <th>Pages</th>
                  <th>Added</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((d) => (
                  <tr key={d.id} className={selected.has(d.id) ? "checked-row" : undefined}>
                    {canIngest && (
                      <td>
                        <label className="select-doc">
                          <input
                            disabled={starting}
                            type="checkbox"
                            aria-label={`Select ${d.filename}`}
                            checked={selected.has(d.id)}
                            onChange={() => toggle(d.id)}
                          />
                        </label>
                      </td>
                    )}
                    <td>
                      <div className="file-cell">
                        <FileMark name={d.filename} />
                        <div>
                          <Link to={`/documents/${d.id}`}>{d.filename}</Link>{" "}
                          {d.is_synthetic && <SyntheticBadge />}
                          <div className="small muted">
                            <DocTypeLabel doc={d} />
                          </div>
                        </div>
                      </div>
                    </td>
                    <td title={[d.status_detail, `SHA-256 ${d.sha256}`, d.confidentiality].filter(Boolean).join("\n")}>
                      <StatusBadge status={d.status} />
                    </td>
                    <td>
                      {d.page_count ?? "–"} <span className="small muted">· {formatBytes(d.size_bytes)}</span>
                    </td>
                    <td>{formatDateTime(d.ingested_at)}</td>
                  </tr>
                ))}
                {shown.length === 0 && (
                  <tr>
                    <td colSpan={canIngest ? 5 : 4} className="muted">
                      No file matches “{query}”.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
