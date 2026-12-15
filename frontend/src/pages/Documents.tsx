import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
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
import { DOC_TYPE_LABELS, formatBytes, formatDateTime, isBusy, shortHash } from "../format";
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
  const [formKey, setFormKey] = useState(0);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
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
      setFile(null);
      setFormKey((k) => k + 1);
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
    <form className="card form-grid" onSubmit={submit} key={formKey}>
      <h2>Upload a document</h2>
      <label className="span-2">
        File (PDF recommended)
        <input
          type="file"
          accept=".pdf,.xlsx,.docx,.csv,.json,.png,.jpg,.jpeg"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          required
        />
      </label>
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
        <select value={confidentiality} onChange={(e) => setConfidentiality(e.target.value as Confidentiality)}>
          {CONFIDENTIALITY.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </label>
      <label>
        Version
        <input value={version} onChange={(e) => setVersion(e.target.value)} placeholder="e.g. RHP v2" maxLength={64} />
      </label>
      <label>
        Document date
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
      </label>
      <label>
        Owner
        <input value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Team or person" maxLength={128} />
      </label>
      <label className="check">
        <input type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} />
        This is synthetic test data, not a real Tonbo document
      </label>
      {error && (
        <div className="span-2">
          <ErrorNote message={error} />
          {duplicateId && <Link to={`/documents/${duplicateId}`}>Open the existing copy</Link>}
        </div>
      )}
      <div className="span-2">
        <button className="btn btn-primary" type="submit" disabled={!file || busy}>
          {busy ? "Uploading…" : "Upload and read"}
        </button>
      </div>
    </form>
  );
}

export default function Documents() {
  const docs = useLoad(api.documents, [], (list) => list.some((d) => isBusy(d.status)));
  const navigate = useNavigate();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [runError, setRunError] = useState<string | null>(null);

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }

  async function startRun() {
    setRunError(null);
    try {
      await api.createRun([...selected]);
      navigate("/runs");
    } catch (e) {
      setRunError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <>
      <PageHeader
        title="Documents"
        subtitle="Every source file is fingerprinted (SHA-256) when it is registered, so any change is detectable."
        actions={
          <button className="btn btn-primary" disabled={selected.size === 0} onClick={startRun}>
            Start run on {selected.size || "selected"} document{selected.size === 1 ? "" : "s"}
          </button>
        }
      />
      {runError && <ErrorNote message={runError} />}
      <UploadForm onUploaded={docs.reload} />

      <section>
        <h2>Document registry</h2>
        {docs.error && <ErrorNote message={docs.error} onRetry={docs.reload} />}
        {!docs.data && !docs.error && <Loading what="documents" />}
        {docs.data?.length === 0 && (
          <EmptyState title="Nothing registered yet">
            Upload a file above. Scanned pages are detected and read automatically.
          </EmptyState>
        )}
        {docs.data && docs.data.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th aria-label="Select" />
                  <th>File</th>
                  <th>Type</th>
                  <th>Status</th>
                  <th>Pages</th>
                  <th>Size</th>
                  <th>SHA-256</th>
                  <th>Version / date</th>
                  <th>Added</th>
                </tr>
              </thead>
              <tbody>
                {docs.data.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${d.filename}`}
                        checked={selected.has(d.id)}
                        onChange={() => toggle(d.id)}
                      />
                    </td>
                    <td>
                      <Link to={`/documents/${d.id}`}>{d.filename}</Link> {d.is_synthetic && <SyntheticBadge />}
                    </td>
                    <td>
                      <DocTypeLabel doc={d} />
                    </td>
                    <td>
                      <StatusBadge status={d.status} />
                      {d.status_detail && <div className="small muted">{d.status_detail}</div>}
                    </td>
                    <td>{d.page_count ?? "-"}</td>
                    <td>{formatBytes(d.size_bytes)}</td>
                    <td>
                      <code title={d.sha256}>{shortHash(d.sha256)}</code>
                    </td>
                    <td>
                      {[d.version_label, d.document_date].filter(Boolean).join(" · ") || "-"}
                      <div className="small muted">{d.confidentiality}</div>
                    </td>
                    <td>{formatDateTime(d.ingested_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
