import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  FilePenLine,
  Fingerprint,
  ListChecks,
  LogOut,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import { api, ApiError, demo, hasSnapshot, sessions, staticOnly, type Access, type Identity } from "./api";
import { LiveUpdates, UpdateStatus } from "./LiveUpdates";
import { Loading } from "./components";
import Logo from "./landing/Logo";
import { Contours } from "./landing/Contours";
import "./workbench/session.css";

export const IdentityContext = createContext<Identity | null>(null);
export const useIdentity = () => useContext(IdentityContext);
export function useCanIngest() {
  const identity = useIdentity();
  return !demo && !identity?.evaluation && identity?.role !== "reviewer";
}

const scenarios = [
  {
    role: "analyst",
    title: "Check the figures",
    icon: FilePenLine,
    detail:
      "Check a price discrepancy against the allocation letter. See how your correction changes the calculation, then review the rating and submit.",
  },
  {
    role: "reviewer",
    title: "Review a submission",
    icon: ListChecks,
    detail:
      "Read the analyst’s draft and inspect the conditions behind it. Approve or reject the submission and see your reason in the audit trail.",
  },
] as const;

// A second channel in this same tab also receives the message. Refresh other tabs only.
const tabId = crypto.getRandomValues(new Uint32Array(4)).join("-");

function signalChange() {
  if (typeof BroadcastChannel === "undefined") return;
  const channel = new BroadcastChannel("auris-session");
  channel.postMessage(tabId);
  channel.close();
}

export function SessionGate({ children }: { children: ReactNode }) {
  const [access, setAccess] = useState<Access | null>(null);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  const navigate = useNavigate();
  const user = access?.user;
  useEffect(() => {
    if (demo) return;
    let active = true;
    sessions
      .current()
      .then((data) => {
        if (active) setAccess(data);
      })
      .catch((err) => {
        if (!active) return;
        // A static deployment can still open the sample while session storage is unconfigured.
        if (
          hasSnapshot &&
          err instanceof ApiError &&
          err.status === 503 &&
          err.detail === "Evaluation storage is not configured."
        ) {
          const sample = new URL(window.location.href);
          sample.searchParams.set("snapshot", "auto");
          window.location.replace(sample);
          return;
        }
        setError(
          hasSnapshot
            ? "Interactive cases are unavailable right now. You can still inspect the read-only sample."
            : err.message,
        );
      });
    return () => {
      active = false;
    };
  }, [attempt]);
  useEffect(() => {
    if (demo) return;
    const refresh = () => {
      setAccess(null);
      setError("");
      retry((n) => n + 1);
      navigate("/dashboard", { replace: true });
    };
    const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("auris-session");
    if (channel)
      channel.onmessage = (event) => {
        if (event.data !== tabId) refresh();
      };
    const ttl = user
      ? window.setTimeout(refresh, Math.max(1000, user.expires * 1000 - Date.now() + 1000))
      : undefined;
    window.addEventListener("auris:expired", refresh);
    return () => {
      channel?.close();
      clearTimeout(ttl);
      window.removeEventListener("auris:expired", refresh);
    };
  }, [user, navigate]);

  async function enter(which: string, action: () => Promise<Identity>) {
    setPending(which);
    setError("");
    try {
      const identity = await action();
      signalChange();
      const run = identity.evaluation ? (await api.runs())[0] : null;
      navigate(run ? `/runs/${run.id}?tab=review` : "/dashboard", { replace: true });
      setAccess((prev) => prev && { ...prev, user: identity });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open this workspace.");
    } finally {
      setPending("");
    }
  }
  if (demo) return children;
  if (user)
    return (
      <IdentityContext value={user} key={user.version}>
        <LiveUpdates initial={user.version}>{children}</LiveUpdates>
      </IdentityContext>
    );
  if (!access && !error) return <Loading what="your workspace" />;
  return (
    <div className="access">
      <header>
        <Logo />
        {access?.staff_login && access.guest_access && (
          <a
            href="#staff-login"
            onClick={() =>
              document.querySelector<HTMLDetailsElement>("#staff-login")?.setAttribute("open", "")
            }
          >
            Staff sign in <ArrowRight size={17} />
          </a>
        )}
      </header>
      <main>
        {access?.guest_access && (
          <>
            <div className="access-kicker">
              <ShieldCheck size={19} /> Seven source documents · Two roles
            </div>
            <h1>Review an IPO appraisal.</h1>
            <p>Trace a figure to its source or decide whether to approve a draft. No registration required.</p>
            <div className="scenario-list">
              {scenarios.map(({ role, title, detail, icon: Icon }) => (
                <button
                  type="button"
                  key={role}
                  disabled={!!pending}
                  onClick={() => enter(role, () => sessions.start(role))}
                  aria-label={`Enter as ${role}`}
                >
                  <Contours />
                  <Icon size={32} aria-hidden="true" />
                  <strong>{title}</strong>
                  <span>{detail}</span>
                  <b>
                    {pending === role ? "Opening…" : `Enter as ${role}`} <ArrowRight size={18} />
                  </b>
                </button>
              ))}
            </div>
            <p className="access-note">
              Each role opens a separate case for two hours. We use synthetic documents to protect confidential
              deal information. Release is disabled.
            </p>
          </>
        )}
        {access?.staff_login && (
          <details id="staff-login" open={!access.guest_access}>
            <summary>
              <Fingerprint size={21} />
              Staff sign in
            </summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const form = new FormData(e.currentTarget);
                void enter("staff", () =>
                  sessions.login(String(form.get("account")), String(form.get("password"))),
                );
              }}
            >
              <label>
                Account
                <input name="account" autoComplete="username" required maxLength={96} />
              </label>
              <label>
                Password
                <input
                  type="password"
                  name="password"
                  autoComplete="current-password"
                  required
                  maxLength={256}
                />
              </label>
              <button className="btn btn-primary" disabled={!!pending}>
                {pending === "staff" ? "Signing in…" : "Sign in"}
              </button>
            </form>
          </details>
        )}
        {access && !access.staff_login && !access.guest_access && (
          <p>Access is disabled. Ask your administrator to configure an account.</p>
        )}
        {error && <p role="alert">{error}</p>}
        {!access && (
          <button
            type="button"
            className="btn"
            onClick={() => {
              setError("");
              retry((n) => n + 1);
            }}
          >
            Retry connection
          </button>
        )}
        {hasSnapshot && (
          <a className="fallback-link" href="/dashboard?snapshot=1">
            Explore the read-only sample
          </a>
        )}
      </main>
    </div>
  );
}

export function SessionMenu() {
  const user = useIdentity();
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  if (demo) return staticOnly ? null : <a href="/dashboard">Choose a role</a>;
  if (!user) return null;
  async function leave(reset: boolean) {
    try {
      if (reset && user?.guest) await sessions.start(user.role);
      else await sessions.logout();
      signalChange();
      if (reset) window.location.replace("/runs/" + (await api.runs())[0]!.id + "?tab=review");
      else window.location.replace("/dashboard");
    } catch {
      setError("Could not change session. Please retry.");
    }
  }
  return (
    <div className="session-actions">
      <button
        type="button"
        className="system-trigger"
        popoverTarget="account-menu"
        onClick={() => setConfirming(false)}
      >
        <ShieldCheck size={18} />
        {user.role === "reviewer" ? "Reviewer" : "Analyst"}
      </button>
      <div id="account-menu" popover="auto">
        <strong>{user.actor}</strong>
        <UpdateStatus />
        <p>
          {user.evaluation ? "Synthetic case · Release disabled" : "Staff workspace"} · Session ends{" "}
          {new Date(user.expires * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
        </p>
        {user.evaluation && <p>Leaving clears this copy. Download your audit first.</p>}
        {user.guest && (
          <button className="btn" onClick={() => (confirming ? leave(true) : setConfirming(true))}>
            <RotateCcw size={16} />
            {confirming ? "Confirm reset" : "Reset this case"}
          </button>
        )}
        <button className="btn" onClick={() => leave(false)}>
          <LogOut size={16} />
          {user.guest ? "End session & switch role" : "Sign out"}
        </button>
        {error && <p role="alert">{error}</p>}
      </div>
    </div>
  );
}
