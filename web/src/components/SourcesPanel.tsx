import { CitationCard } from "@/components/CitationCard";
import { CitationSkeleton } from "@/components/ui/Skeleton";
import type { Citation } from "@/types";

interface SourcesPanelProps {
  citations: Citation[];
  loading: boolean;
  hasAsked: boolean;
}

export function SourcesPanel({ citations, loading, hasAsked }: SourcesPanelProps) {
  return (
    <aside className="flex w-[380px] shrink-0 flex-col border-l border-line bg-bg">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-line px-5">
        <h2 className="label-micro text-subtle">Sources</h2>
        {citations.length > 0 && (
          <span className="tabular text-[11px] text-subtle">{citations.length}</span>
        )}
      </header>

      <div className="flex-1 overflow-y-auto">
        {loading && citations.length === 0 && (
          <div className="divide-y divide-line">
            {[0, 1, 2].map((i) => (
              <CitationSkeleton key={i} />
            ))}
          </div>
        )}

        {!loading && citations.length === 0 && (
          <p className="px-5 py-6 text-[12px] leading-relaxed text-subtle">
            {hasAsked
              ? "No records matched. Try a street name, a file number like 0263-2025, or a committee."
              : "Sources appear here the moment they are retrieved — before the answer finishes writing."}
          </p>
        )}

        {citations.length > 0 && (
          <div className="divide-y divide-line">
            {citations.map((citation) => (
              <CitationCard key={citation.number} citation={citation} />
            ))}
          </div>
        )}
      </div>
    </aside>
  );
}
