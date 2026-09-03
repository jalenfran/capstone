import { useCallback, useEffect, useState } from "react";
import { fetchStatus } from "@/lib/api";
import type { IndexStatus } from "@/types";

export function useStatus() {
  const [status, setStatus] = useState<IndexStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      setStatus(await fetchStatus(signal));
      setError(null);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(err instanceof Error ? err.message : "Cannot reach the API.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    // Fetching backend health is exactly the "synchronize with an external
    // system" case that effects exist for. The setState calls inside refresh()
    // happen after an await, not synchronously during the effect, so this does
    // not cascade renders -- but the rule cannot see across the await boundary.
    // eslint-disable-next-line react/set-state-in-effect
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh]);

  return { status, loading, error, refresh };
}
