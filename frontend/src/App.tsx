import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { ReviewDrafts, useDraftBook } from "./useReviewDraft";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import {
  ChevronDown,
  CircleCheck,
  Eye,
  Keyboard,
  FileChartColumn,
  Files,
  LayoutDashboard,
  ListTree,
  Server,
  ServerOff,
} from "lucide-react";
import { SessionGate, SessionMenu, useIdentity } from "./Session";
import { api, demo } from "./api";
import { useLoad } from "./hooks";
import Logo from "./landing/Logo";
import Dashboard from "./pages/Dashboard";
import DocumentView from "./pages/DocumentView";
import Documents from "./pages/Documents";
import Landing from "./pages/Landing";
import Pitch from "./pages/Pitch";
import Reports from "./pages/Reports";
import RunDetail from "./pages/RunDetail";
import Runs from "./pages/Runs";

const NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/documents", label: "Documents", icon: Files },
  { to: "/runs", label: "Runs", icon: ListTree },
  { to: "/reports", label: "Reports", icon: FileChartColumn },
];

function Health() {
  const { data, error } = useLoad(() => (demo ? Promise.resolve(null) : api.health()), []);
  const connected = data?.status === "ok";
  const label = demo
    ? "Read-only demo"
    : error
      ? "Server unreachable"
      : !data
        ? "Checking server…"
        : connected
          ? "Server connected"
          : "Server degraded";
  const Icon = demo ? Eye : connected ? CircleCheck : data || error ? ServerOff : Server;
  return (
    <>
      <button
        className={`system-trigger ${error || (data && !connected) ? "offline" : ""}`}
        type="button"
        popoverTarget="desk-info"
        aria-label={`${label}. System and shortcuts`}
      >
        <Icon size={17} aria-hidden="true" />
        <span>{label}</span>
        <ChevronDown size={15} aria-hidden="true" />
      </button>
      <aside id="desk-info" aria-label="System and shortcuts" popover="auto">
        <strong>{label}</strong>
        {demo && (
          <p>
            Explore synthetic documents, inspect evidence and download drafts. Decisions are disabled in this sample.
          </p>
        )}
        {data && (
          <p>
            v{data.version} · {data.storage} storage
            <br />
            OCR · {data.ocr_engine ?? "not installed"}
          </p>
        )}
        <h2>
          <Keyboard size={18} /> Keyboard shortcuts
        </h2>
        {NAV.map(({ label }, i) => (
          <div key={label}>
            {label}
            <kbd>Alt + Shift + {i + 1}</kbd>
          </div>
        ))}
      </aside>
    </>
  );
}

function ReviewSession({ children }: { children: ReactNode }) {
  const book = useDraftBook();
  return <ReviewDrafts value={book}>{children}</ReviewDrafts>;
}

function Workbench() {
  const identity = useIdentity();
  const navigate = useNavigate();
  useEffect(() => {
    const go = (e: KeyboardEvent) => {
      if (
        !e.altKey ||
        !e.shiftKey ||
        e.metaKey ||
        e.ctrlKey ||
        e.isComposing ||
        e.repeat ||
        (e.target instanceof HTMLElement &&
          (e.target.isContentEditable || e.target.closest("input, textarea, select, dialog")))
      )
        return;
      const page = NAV.find((_, i) => e.code === "Digit" + (i + 1));
      if (page) {
        e.preventDefault();
        void navigate(page.to);
      }
    };
    window.addEventListener("keydown", go);
    return () => window.removeEventListener("keydown", go);
  }, [navigate]);
  return (
    <div className="shell">
      <a href="#workspace" className="skip">
        Skip to workspace
      </a>
      <header className="desk-bar">
        <div className="desk-width">
          <div className="desk-brand">
            <Logo />
            <div className="principle" role="note">
              {demo ? (
                <>
                  <strong>Synthetic workspace</strong>Read-only example
                </>
              ) : (
                <>
                  {identity?.evaluation ? <><strong>IPO appraisal</strong>Sample data · Release disabled</> :
                    <><strong>Draft workspace</strong>Human approval required for release</>}
                </>
              )}
            </div>
          </div>
          <nav aria-label="Main">
            {NAV.map(({ to, label, icon: Icon }, i) => (
              <NavLink
                key={to}
                to={to}
                aria-keyshortcuts={`Alt+Shift+${i + 1}`}
                title={`${label} · Alt + Shift + ${i + 1}`}
              >
                <Icon aria-hidden="true" size={19} /> {label}
              </NavLink>
            ))}
          </nav>
          <div className="desk-tools">{!identity?.evaluation && <Health />}<SessionMenu /></div>
        </div>
      </header>
      <main id="workspace" className="desk-width" tabIndex={-1}>
        <Routes>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/documents" element={<Documents />} />
          <Route path="/documents/:documentId" element={<DocumentView />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:runId" element={<RunDetail />} />
          <Route path="/reports" element={<Reports />} />
          <Route
            path="*"
            element={
              <p>
                Page not found. <Link to="/dashboard">Return to dashboard</Link>
              </p>
            }
          />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  const { pathname } = useLocation();
  const navigation = useNavigationType();
  const lastPage = useRef(pathname);
  useLayoutEffect(() => {
    if (lastPage.current !== pathname && navigation !== "POP" && !window.location.hash) window.scrollTo(0, 0);
    lastPage.current = pathname;
    const page = NAV.find((item) => pathname.startsWith(item.to));
    const title = pathname.replace(/\/$/, "") === "/pitch" ? "IPO appraisal pitch" : page?.label;
    document.title = title ? title + " · AUris" : "AUris · Evidence-first IPO appraisal";
  }, [navigation, pathname]);
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/pitch" element={<Pitch />} />
      <Route path="/pitch.html" element={<Navigate replace to="/pitch" />} />
      <Route path="/index.html" element={<Navigate replace to="/" />} />
      <Route
        path="/*"
        element={
          <SessionGate>
            <ReviewSession>
              <Workbench />
            </ReviewSession>
          </SessionGate>
        }
      />
    </Routes>
  );
}
