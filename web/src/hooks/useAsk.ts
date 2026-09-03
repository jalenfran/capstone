import { useCallback, useRef, useState } from "react";
import { streamAsk } from "@/lib/api";
import type { Citation, Tier } from "@/types";

export interface AskState {
  question: string;
  answer: string;
  citations: Citation[];
  warnings: string[];
  officialCount: number;
  communityCount: number;
  status: "idle" | "retrieving" | "streaming" | "done" | "error";
  error: string | null;
}

const INITIAL: AskState = {
  question: "",
  answer: "",
  citations: [],
  warnings: [],
  officialCount: 0,
  communityCount: 0,
  status: "idle",
  error: null,
};

/**
 * Owns the ask lifecycle.
 *
 * `retrieving` and `streaming` are separate states on purpose: retrieval takes
 * ~70ms and generation takes 8-25s, so the UI shows source skeletons for an
 * instant and then real sources beside a still-writing answer. Collapsing them
 * into one "loading" flag would throw that distinction away.
 */
export function useAsk() {
  const [state, setState] = useState<AskState>(INITIAL);
  const abortRef = useRef<AbortController | null>(null);

  const stop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setState((s) =>
      s.status === "streaming" || s.status === "retrieving" ? { ...s, status: "done" } : s,
    );
  }, []);

  const ask = useCallback(
    async (question: string, k: number, tiers: Tier[] | null, communityWeight: number) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setState({ ...INITIAL, question, status: "retrieving" });

      try {
        for await (const event of streamAsk(
          { question, k, tiers, communityWeight },
          controller.signal,
        )) {
          if (controller.signal.aborted) return;

          switch (event.type) {
            case "citations":
              setState((s) => ({
                ...s,
                citations: event.citations,
                warnings: event.warnings,
                officialCount: event.official_count,
                communityCount: event.community_count,
                status: "streaming",
              }));
              break;

            case "token":
              // Functional update: tokens arrive faster than React commits.
              setState((s) => ({ ...s, answer: s.answer + event.text }));
              break;

            case "done":
              setState((s) => ({ ...s, status: "done" }));
              break;

            case "error":
              setState((s) => ({ ...s, status: "error", error: event.message }));
              break;
          }
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        setState((s) => ({
          ...s,
          status: "error",
          error: err instanceof Error ? err.message : "Something went wrong.",
        }));
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [],
  );

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setState(INITIAL);
  }, []);

  return { state, ask, stop, reset };
}
