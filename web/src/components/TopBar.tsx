import { BookOpen, SlidersHorizontal } from "lucide-react";

import { InfoPopover } from "@/components/InfoPopover";
import { cn } from "@/lib/utils";
import type { IndexStatus } from "@/types";

const ICON_BUTTON = cn(
  "relative flex h-11 w-11 items-center justify-center rounded-md text-muted",
  "transition-colors hover:bg-raised hover:text-text",
);

interface TopBarProps {
  status: IndexStatus | null;
  loading: boolean;
  onOpenFilters: () => void;
  onOpenSources: () => void;
  sourceCount: number;
}

export function TopBar({ status, loading, onOpenFilters, onOpenSources, sourceCount }: TopBarProps) {
  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-line bg-surface px-3 sm:px-5">
      <div className="flex min-w-0 items-center gap-2">
        <button
          type="button"
          onClick={onOpenFilters}
          aria-label="Open filters"
          className={cn(ICON_BUTTON, "-ml-1 lg:hidden")}
        >
          <SlidersHorizontal className="h-4 w-4" />
        </button>
        <div className="flex min-w-0 items-baseline gap-2.5">
          <span className="truncate font-serif text-[17px] font-medium tracking-[-0.01em] text-text">
            Cite Columbus
          </span>
          <span className="hidden text-[13px] text-muted sm:inline">Civic search</span>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1">
        <InfoPopover status={status} loading={loading} />

        <button
          type="button"
          onClick={onOpenSources}
          aria-label={sourceCount > 0 ? `Open sources (${sourceCount})` : "Open sources"}
          className={cn(ICON_BUTTON, "-mr-1 xl:hidden")}
        >
          <BookOpen className="h-4 w-4" />
          {sourceCount > 0 && (
            <span className="tabular absolute -right-0.5 -top-0.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-accent px-1 text-[11px] font-medium text-bg">
              {sourceCount}
            </span>
          )}
        </button>
      </div>
    </header>
  );
}
