import { Link, NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api";
import Brand from "./Brand";
import { useLoad } from "./hooks";
import Dashboard from "./pages/Dashboard";
import DocumentView from "./pages/DocumentView";
import Documents from "./pages/Documents";
import Landing from "./pages/Landing";
import Reports from "./pages/Reports";
import RunDetail from "./pages/RunDetail";
import Runs from "./pages/Runs";

const NAV = [
  { to: "/dashboard", label: "Dashboard", end: true },
  { to: "/documents", label: "Documents", end: false },
  { to: "/runs", label: "Runs", end: false },
  { to: "/reports", label: "Reports", end: false },
];

function Health() {
  const { data, error } = useLoad(api.health, [], undefined);
  if (error) return <p className="health health-bad">Server unreachable</p>;
  if (!data) return <p className="health muted">Checking server…</p>;
  const ok = data.status === "ok";
  return (
    <div className={`health ${ok ? "health-ok" : "health-bad"}`}>
      <p>
        <span className="dot" /> {ok ? "Server connected" : "Server degraded"}
      </p>
      <p className="small muted">
        v{data.version} · storage: {data.storage}
        <br />
        OCR: {data.ocr_engine ?? "not installed"}
      </p>
    </div>
  );
}

function Workbench() {
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <Link to="/" className="brand-mark" aria-label="AURIS home">
            <Brand />
          </Link>
          <span className="brand-sub">IPO appraisal workbench</span>
        </div>
        <nav aria-label="Main">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <Health />
      </aside>
      <div className="main">
        <div className="principle" role="note">
          AI extracts · Code calculates · Humans approve. Everything here is a draft for review.
        </div>
        <main>
          <Routes>
            <Route path="/dashboard" element={<Dashboard />} />
            <Route path="/documents" element={<Documents />} />
            <Route path="/documents/:documentId" element={<DocumentView />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/runs/:runId" element={<RunDetail />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="*" element={<p>Page not found.</p>} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/*" element={<Workbench />} />
    </Routes>
  );
}
