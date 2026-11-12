import { CitationCard } from "@/components/CitationCard";
import { SidePanel, SidePanelClose } from "@/components/ui/SidePanel";
import { CitationSkeleton } from "@/components/ui/Skeleton";
import type { Citation } from "@/types";

interface SourcesPanelProps {
  open: boolean;
  onClose: () => void;
  citations: Citation[];
  loading: boolean;
  hasAsked: boolean;
}

export function SourcesPanel({ open, onClose, citations, loading, hasAsked }: SourcesPanelProps) {
  return (
    <SidePanel
      side="right"
      inlineAt="xl"
      open={open}
      onClose={onClose}
      label="Sources"
      className="w-[380px] bg-bg"
    >
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-line px-5">
        <h2 className="text-sm font-semibold text-text">Sources</h2>
        <div className="flex items-center gap-3">
          {citations.length > 0 && (
            <span className="tabular text-[13px] text-muted">{citations.length}</span>
          )}
          <SidePanelClose inlineAt="xl" onClose={onClose} />
        </div>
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
          <p className="px-5 py-6 text-sm leading-relaxed text-muted">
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
    </SidePanel>
  );
}
