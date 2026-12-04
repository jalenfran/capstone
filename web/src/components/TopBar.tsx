import { BookOpen, SlidersHorizontal } from "lucide-react";

import { InfoPopover } from "@/components/InfoPopover";
import { navigate } from "@/lib/router";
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
        <a
          href="/"
          onClick={(e) => {
            e.preventDefault();
            navigate("/");
          }}
          className="flex min-h-11 min-w-0 items-center gap-2.5 rounded-md"
        >
          {/* The mark is the favicon: three records of falling weight, the
              tallest official, the shortest community. */}
          <svg aria-hidden viewBox="0 0 16 16" className="h-4 w-4 shrink-0">
            <rect x="2" y="2" width="2.5" height="12" rx="1.25" fill="var(--color-accent)" />
            <rect x="6.75" y="5" width="2.5" height="9" rx="1.25" fill="var(--color-src-coldata)" />
            <rect x="11.5" y="8" width="2.5" height="6" rx="1.25" fill="var(--color-community)" />
          </svg>
          <span className="truncate font-serif text-[17px] font-medium tracking-[-0.01em] text-text">
            Cite Columbus
          </span>
          <span className="hidden text-[13px] text-muted sm:inline">Civic search</span>
        </a>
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
