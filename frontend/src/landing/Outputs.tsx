import { ArrowDownToLine, Archive, FileSpreadsheet, FileText, ListChecks } from "lucide-react";
import { Link } from "react-router-dom";
import Logo from "./Logo";

const files = [
  { name: "IPO workbook", file: "ipo-working.xlsx", type: "XLSX", icon: FileSpreadsheet },
  { name: "Investment committee note", file: "ic-note.docx", type: "DOCX", icon: FileText },
  { name: "Exceptions & compliance", file: "exceptions-compliance.xlsx", type: "XLSX", icon: ListChecks },
  { name: "Full audit package", file: "audit.zip", type: "ZIP", icon: Archive },
];

export default function Outputs() {
  return (
    <section id="outputs" className="outputs" aria-labelledby="files-title">
      <div className="story-width">
        <div className="output-grid">
          <div>
            <span className="eyeline">Deliverables</span>
            <h2 id="files-title">
              Take the drafts <br />
              with you.
            </h2>
            <p>
              Download the sample appraisal built from synthetic documents. The audit ZIP includes all three drafts, source
              references and file checksums.
            </p>
          </div>
          <div className="file-list">
            {files.map(({ name, file, type, icon: Icon }) => (
              <a href={`/examples/${file}`} download={`AUris-SYNTHETIC-DRAFT-${file}`} key={name}>
                <Icon aria-hidden="true" />
                <span>{name}</span>
                <small>{type}</small>
                <ArrowDownToLine aria-label="Download" size={19} />
              </a>
            ))}
          </div>
        </div>
        <footer>
          <Logo />
          <span>Investment decisions stay with the authorised reviewer.</span>
          <Link to="/dashboard">Open workbench ↗</Link>
        </footer>
      </div>
    </section>
  );
}
