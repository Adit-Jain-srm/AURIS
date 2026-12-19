import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, sessions } from "./api";
import { WorkspaceVersion } from "./hooks";

const Connection = createContext("Connecting to updates");

export function UpdateStatus() {
  const state = useContext(Connection);
  return (
    <span className="connection-state" role="status">
      {state}
    </span>
  );
}

/** One stream per tab. Only an opaque session tag and monotonic revision cross the wire. */
export function LiveUpdates({ initial, children }: { initial: string; children: ReactNode }) {
  const [version, setVersion] = useState(initial);
  const [state, setState] = useState("Connecting to updates");

  useEffect(() => {
    let disposed = false;
    let source: EventSource | undefined;
    let lastMessage = 0;
    let checking = false;
    const session = initial.split(":")[0];

    function expired() {
      if (disposed) return;
      disposed = true;
      source?.close();
      window.dispatchEvent(new Event("auris:expired"));
    }

    function apply(next: string) {
      if (disposed) return;
      if (next.split(":")[0] !== session) return expired();
      // A slow fallback request may finish after the stream has recovered.
      setVersion((prev) => (Number(next.split(":")[1]) > Number(prev.split(":")[1]) ? next : prev));
    }

    function connect() {
      if (disposed || typeof EventSource === "undefined") return;
      source = new EventSource("/api/session/events");
      source.onmessage = (event) => {
        if (disposed) return;
        lastMessage = Date.now();
        setState("Live updates connected");
        apply(event.data);
      };
      source.addEventListener("expired", expired);
      source.onerror = () => {
        if (!disposed) lastMessage = 0; // EventSource retries automatically.
      };
    }

    async function check() {
      if (disposed || checking || Date.now() - lastMessage < 22000) return;
      checking = true;
      try {
        const result = await sessions.version();
        if (disposed) return;
        apply(result.version);
        if (!lastMessage || Date.now() - lastMessage >= 22000) {
          setState("Checking for updates every 5 seconds");
          if (source && source.readyState === EventSource.CLOSED) connect();
        }
      } catch (error) {
        if (disposed) return;
        if (error instanceof ApiError && error.status === 401) expired();
        else setState("Updates interrupted. Retrying…");
      } finally {
        checking = false;
      }
    }

    connect();
    const timer = window.setInterval(check, 5000);
    window.addEventListener("online", check);
    return () => {
      disposed = true;
      source?.close();
      clearInterval(timer);
      window.removeEventListener("online", check);
    };
  }, [initial]);

  return (
    <Connection value={state}>
      <WorkspaceVersion value={version}>{children}</WorkspaceVersion>
    </Connection>
  );
}
