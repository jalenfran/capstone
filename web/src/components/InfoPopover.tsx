import { AlertCircle, Info } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import { bySourceOrder, sourceSwatch } from "@/lib/sources";
import { cn } from "@/lib/utils";
import type { IndexStatus } from "@/types";

const SOURCE_NAMES: Record<string, string> = {
  legistar: "City Council",
  coldata: "Code enforcement",
  permits: "Building permits",
  liquor: "Liquor permits",
  inspections: "Food inspections",
  violations: "Health violations",
  zoning_code: "Zoning code",
  commissions: "Area commissions",
  reddit: "Reddit",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="label-section text-subtle">{title}</h2>
      {children}
    </section>
  );
}

function CorpusBreakdown({ status }: { status: IndexStatus }) {
  const { tiers, sources, chunks } = status.index;
  const official = tiers.official ?? 0;
  const community = tiers.community ?? 0;
  const entries = Object.entries(sources).sort(([a], [b]) => bySourceOrder(a, b));
  const total = entries.reduce((sum, [, count]) => sum + count, 0) || 1;

  return (
    <div className="space-y-3">
      {/* A single proportional bar reads faster than a column of numbers, and it
          makes the corpus imbalance — far more official text than community
          text, with Reddit as the last segment — impossible to miss. That
          imbalance is a real caveat about the answers. The legend below names
          every colour, so identity never rests on hue alone. */}
      <div className="flex h-2 gap-0.5" role="img"
           aria-label={`${official} official and ${community} community passages`}>
        {entries.map(([id, count]) =>
          count > 0 ? (
            <div
              key={id}
              className={cn("min-w-[3px] rounded-[2px]", sourceSwatch(id))}
              style={{ flexGrow: count / total }}
            />
          ) : null,
        )}
      </div>

      <dl className="space-y-1.5">
        {entries.map(([id, count]) => (
          <div key={id} className="flex items-baseline justify-between gap-3">
            <dt className="flex min-w-0 items-center gap-2 text-[13px] text-muted">
              <span aria-hidden className={cn("h-2 w-2 shrink-0 rounded-full", sourceSwatch(id))} />
              <span className="truncate">{SOURCE_NAMES[id] ?? id}</span>
            </dt>
            <dd className="tabular text-[13px] text-text">{count.toLocaleString()}</dd>
          </div>
        ))}
        <div className="flex items-baseline justify-between gap-3 border-t border-line pt-1.5">
          <dt className="text-[13px] font-medium text-text">Total passages</dt>
          <dd className="tabular text-[13px] text-text">{chunks.toLocaleString()}</dd>
        </div>
      </dl>
    </div>
  );
}

interface InfoPopoverProps {
  status: IndexStatus | null;
  loading: boolean;
}

/** Corpus makeup and model details, kept out of the way behind an "i" button. */
export function InfoPopover({ status, loading }: InfoPopoverProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label="About the data and models"
        aria-expanded={open}
        aria-haspopup="dialog"
        className={cn(
          "flex h-11 w-11 items-center justify-center rounded-md text-muted",
          "transition-colors hover:bg-raised hover:text-text",
          open && "bg-raised text-text",
        )}
      >
        <Info className="h-4 w-4" />
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="About the data and models"
          className={cn(
            "absolute right-0 top-full z-50 mt-2 w-[300px] max-w-[calc(100vw-32px)]",
            "space-y-6 rounded-lg border border-line-strong bg-surface p-5 shadow-[0_16px_40px_-16px_rgba(0,0,0,0.65)]",
          )}
        >
          <Section title="Corpus">
            {loading && !status ? (
              <div className="space-y-2">
                <Skeleton className="h-1.5 w-full" />
                <Skeleton className="h-3 w-full" />
                <Skeleton className="h-3 w-full" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            ) : status?.index.exists ? (
              <CorpusBreakdown status={status} />
            ) : (
              <p className="text-[13px] leading-relaxed text-muted">
                No index yet. Run{" "}
                <code className="tabular text-[13px] text-text">make corpus-download</code>, then{" "}
                <code className="tabular text-[13px] text-text">make index</code>.
              </p>
            )}
          </Section>

          {/* The API reports problems it can explain (most often: the embedding
              model the index was built with is not running). Surface them here
              rather than letting the first question be the one to find out. */}
          {status?.error && (
            <Section title="Problem">
              <p className="flex gap-2 text-[13px] leading-relaxed text-muted">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-alert" aria-hidden />
                <span className="min-w-0 break-words">{status.error}</span>
              </p>
            </Section>
          )}

          {status?.llm && (
            <Section title="Models">
              <dl className="space-y-1.5">
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-[13px] text-muted">Answers</dt>
                  <dd className="tabular truncate text-[12px] text-muted" title={status.llm}>
                    {status.llm}
                  </dd>
                </div>
                {status.embedder && (
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-[13px] text-muted">Retrieval</dt>
                    <dd
                      className="tabular truncate text-[12px] text-muted"
                      title={`${status.embedder.name} (${status.embedder.dimensions}d)`}
                    >
                      {status.embedder.name.replace(/^ollama:/, "")}
                    </dd>
                  </div>
                )}
              </dl>
            </Section>
          )}
        </div>
      )}
    </div>
  );
}
