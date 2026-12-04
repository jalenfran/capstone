import { AlertCircle, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AnswerBody } from "@/components/AnswerBody";
import { Composer } from "@/components/Composer";
import { EmptyState } from "@/components/EmptyState";
import { ProvenanceBanner } from "@/components/ProvenanceBanner";
import { StatusRail } from "@/components/StatusRail";
import { SourcesPanel } from "@/components/SourcesPanel";
import { TopBar } from "@/components/TopBar";
import { AnswerSkeleton } from "@/components/ui/Skeleton";
import { Button } from "@/components/ui/Button";
import { useAsk } from "@/hooks/useAsk";
import { takeHandoffQuestion } from "@/lib/router";
import { useStatus } from "@/hooks/useStatus";

/** Backend is unreachable or unusable — say what is wrong and what to run. */
function BackendDown({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex min-h-0 flex-1 overflow-y-auto">
      <div className="m-auto flex max-w-md gap-3 p-8">
        <AlertCircle className="mt-1 h-5 w-5 shrink-0 text-alert" aria-hidden />
        <div>
          <h1 className="font-serif text-[1.75rem] font-medium leading-tight text-balance text-text">
            Nothing is answering on the API
          </h1>
          <p className="mt-3 text-base leading-relaxed text-muted">{message}</p>
          <div className="mt-5 space-y-2 rounded-md border border-line bg-surface p-4">
            <p className="label-section text-subtle">Start the stack</p>
            <pre className="tabular mt-2 text-[13px] leading-relaxed text-muted">
              make up{"\n"}make api
            </pre>
          </div>
          <Button variant="secondary" className="mt-5" onClick={onRetry}>
            <RefreshCw className="h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      </div>
    </div>
  );
}

function NoIndex() {
  return (
    <div className="max-w-md">
      <h1 className="font-serif text-[1.75rem] font-medium leading-tight text-balance text-text">
        No records indexed yet
      </h1>
      <p className="mt-3 text-base leading-relaxed text-muted">
        The search backend is running but holds no documents, so there is nothing to
        answer from.
      </p>
      <pre className="tabular mt-4 rounded-md border border-line bg-surface p-4 text-[13px] leading-relaxed text-muted">
        make corpus-download{"\n"}make index
      </pre>
    </div>
  );
}

export default function App() {
  const { status, loading: statusLoading, error: statusError, refresh } = useStatus();
  const { state, ask, stop, reset } = useAsk();

  const [draft, setDraft] = useState("");
  const [topK, setTopK] = useState(6);
  const [communityWeight, setCommunityWeight] = useState(0.35);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const closeFilters = useCallback(() => setFiltersOpen(false), []);
  const closeSources = useCallback(() => setSourcesOpen(false), []);

  const answerRef = useRef<HTMLDivElement>(null);
  const citationTiers = useMemo(
    () => Object.fromEntries(state.citations.map((c) => [c.number, c.tier])),
    [state.citations],
  );

  // Follow the stream, but only while the reader is already at the bottom —
  // yanking the viewport away from someone who scrolled up to read a citation
  // is worse than not following at all.
  useEffect(() => {
    const el = answerRef.current;
    if (!el || state.status !== "streaming") return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    if (nearBottom) el.scrollTop = el.scrollHeight;
  }, [state.answer, state.status]);

  // A question asked on the landing page arrives in history state; run it once.
  useEffect(() => {
    const question = takeHandoffQuestion();
    if (question) void ask(question, topK, communityWeight);
    // Mount only: the handoff is a one-time event, not a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A failed question is often the first sign that a backend went down after
  // the page loaded (status is otherwise fetched once). Re-check, so the page
  // can say "search is offline" instead of leaving a misleading error.
  useEffect(() => {
    if (state.status === "error") void refresh();
  }, [state.status, refresh]);

  const busy = state.status === "retrieving" || state.status === "streaming";
  const indexReady = Boolean(status?.index.exists);
  const backendDown = Boolean(statusError) || (status ? !status.elasticsearch.reachable : false);

  function submit() {
    const question = draft.trim();
    if (!question) return;
    // Clear the box once the question is sent; it is echoed above the answer.
    setDraft("");
    void ask(question, topK, communityWeight);
  }

  function pickExample(question: string) {
    void ask(question, topK, communityWeight);
  }

  function openSourcesForCitation() {
    // Only needed when the sources panel is a drawer (below Tailwind's xl).
    if (!window.matchMedia("(min-width: 80rem)").matches) setSourcesOpen(true);
  }

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-bg">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:text-text"
      >
        Skip to the question
      </a>
      <TopBar
        status={status}
        loading={statusLoading}
        onOpenFilters={() => setFiltersOpen(true)}
        onOpenSources={() => setSourcesOpen(true)}
        sourceCount={state.citations.length}
      />

      <div className="flex min-h-0 flex-1">
        <StatusRail
          open={filtersOpen}
          onClose={closeFilters}
          topK={topK}
          onTopKChange={setTopK}
          communityWeight={communityWeight}
          onCommunityWeightChange={setCommunityWeight}
          disabled={backendDown}
        />

        {backendDown ? (
          <BackendDown
            message={statusError ?? "Elasticsearch is not reachable from the API."}
            onRetry={() => void refresh()}
          />
        ) : (
          <>
            {/* Main column. max-w keeps the measure readable; it is left-aligned
                inside a wider column rather than centred in the viewport. */}
            <main id="main" tabIndex={-1} className="flex min-w-0 flex-1 flex-col outline-none">
              <div ref={answerRef} className="wash flex-1 overflow-y-auto px-4 py-6 sm:px-8 sm:py-8">
                <div className="max-w-[42rem]">
                  {!indexReady && !statusLoading ? (
                    <NoIndex />
                  ) : state.status === "idle" ? (
                    <EmptyState onPick={pickExample} />
                  ) : (
                    <article className="space-y-5">
                      <h1 className="font-serif text-[1.35rem] font-medium leading-snug text-balance text-text">
                        {state.question}
                      </h1>

                      {(state.status !== "error" || state.citations.length > 0) && (
                        <ProvenanceBanner
                          official={state.officialCount}
                          community={state.communityCount}
                        />
                      )}

                      {/* Whatever was written stays on screen, even if the
                          model failed or the reader stopped it partway. */}
                      {state.answer ? (
                        <AnswerBody
                          text={state.answer}
                          streaming={state.status === "streaming"}
                          tiers={citationTiers}
                          onCite={openSourcesForCitation}
                        />
                      ) : (
                        busy && <AnswerSkeleton />
                      )}

                      {state.stopped && (
                        <p className="text-sm text-muted">
                          {state.answer
                            ? "Stopped. The answer above is incomplete."
                            : "Stopped before the answer started."}
                          {state.citations.length > 0 && " The sources found so far are still listed."}
                        </p>
                      )}

                      {state.status === "error" && (
                        <div role="alert" className="flex gap-3 rounded-md border border-alert/30 bg-alert-dim px-4 py-3">
                          <AlertCircle className="mt-px h-4 w-4 shrink-0 text-alert" aria-hidden />
                          <p className="text-sm leading-relaxed text-muted">{state.error}</p>
                        </div>
                      )}

                      {state.warnings.length > 0 && (
                        <ul className="space-y-1 border-t border-line pt-4">
                          {state.warnings.map((warning) => (
                            <li key={warning} className="text-[13px] leading-snug text-muted">
                              {warning}
                            </li>
                          ))}
                        </ul>
                      )}

                      {(state.status === "done" || state.status === "error") && (
                        <Button variant="ghost" size="sm" onClick={reset} className="-ml-3">
                          Ask something else
                        </Button>
                      )}
                    </article>
                  )}
                </div>
              </div>

              <div className="shrink-0 border-t border-line bg-bg px-4 py-3 sm:px-8 sm:py-4">
                <div className="max-w-[42rem]">
                  <Composer
                    value={draft}
                    onChange={setDraft}
                    onSubmit={submit}
                    onStop={stop}
                    busy={busy}
                    disabled={!indexReady}
                  />
                </div>
              </div>
            </main>

            <SourcesPanel
              open={sourcesOpen}
              onClose={closeSources}
              citations={state.citations}
              loading={state.status === "retrieving"}
              hasAsked={state.status !== "idle"}
            />
          </>
        )}
      </div>
    </div>
  );
}
