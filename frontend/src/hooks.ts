import { createContext, useContext, useCallback, useEffect, useRef, useState } from "react";

export const WorkspaceVersion = createContext("");

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
}

/**
 * Load data from the API. Re-fetches on `reload()` and, while `pollWhile(data)` is true,
 * every `intervalMs` (used to watch documents that are still being read).
 */
export function useLoad<T>(
  loader: () => Promise<T>,
  deps: readonly unknown[],
  pollWhile?: (data: T) => boolean,
  intervalMs = 1500,
): Loaded<T> {
  const version = useContext(WorkspaceVersion);
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const loaderRef = useRef(loader);
  const pollRef = useRef(pollWhile);
  useEffect(() => {
    loaderRef.current = loader;
    pollRef.current = pollWhile;
  });

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const run = async () => {
      try {
        const next = await loaderRef.current();
        if (cancelled) return;
        setData(next);
        setError(null);
        if (pollRef.current?.(next)) timer = setTimeout(run, intervalMs);
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void run();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick, intervalMs, version]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, reload };
}
