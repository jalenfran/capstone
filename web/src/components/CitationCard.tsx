import { ArrowUpRight } from "lucide-react";
import { TierBadge } from "@/components/ui/TierBadge";
import { cn } from "@/lib/utils";
import type { Citation } from "@/types";

const SOURCE_LINK_LABEL: Record<string, string> = {
  legistar: "View on Legistar",
  coldata: "View the case",
  permits: "View the permit",
  liquor: "View on Legistar",
  inspections: "View inspections",
  commissions: "View the listing",
  reddit: "Read the thread",
};

const SOURCE_NAME: Record<string, string> = {
  legistar: "Columbus City Council",
  coldata: "Columbus Open Data",
  permits: "Building permits",
  liquor: "Liquor permits",
  inspections: "Columbus Public Health",
  commissions: "Area commissions",
  reddit: "Reddit",
};

export function CitationCard({ citation }: { citation: Citation }) {
  const official = citation.tier === "official";
  const meta = [citation.file_number, citation.status, citation.date].filter(Boolean);

  return (
    <article
      id={`citation-${citation.number}`}
      className={cn(
        "group relative border-l-2 bg-surface transition-colors duration-100",
        "hover:bg-raised",
        // The rule weight is the tier signal. Official gets the accent; community
        // gets a muted line that reads as "secondary" even in greyscale.
        official ? "border-l-accent" : "border-l-alert",
      )}
    >
      <div className="p-4">
        <div className="flex items-center justify-between gap-2">
          <TierBadge tier={citation.tier} />
          <span className="tabular text-[11px] text-subtle">[{citation.number}]</span>
        </div>

        <h3 className="mt-2.5 text-[13px] font-medium leading-snug text-text">
          {citation.title}
        </h3>

        <p className="mt-1 text-[11px] text-subtle">
          {SOURCE_NAME[citation.source] ?? citation.source}
        </p>

        {meta.length > 0 && (
          <p className="tabular mt-2 text-[11px] text-muted">{meta.join(" · ")}</p>
        )}

        <p className="mt-2.5 line-clamp-3 text-[12px] leading-relaxed text-subtle">
          {citation.snippet}
        </p>

        {citation.url && (
          <a
            href={citation.url}
            target="_blank"
            rel="noreferrer noopener"
            className={cn(
              "mt-3 inline-flex min-h-11 items-center gap-1 text-[12px] font-medium",
              "text-muted transition-colors hover:text-accent",
            )}
          >
            {SOURCE_LINK_LABEL[citation.source] ?? "View the record"}
            <ArrowUpRight className="h-3.5 w-3.5" strokeWidth={2} />
          </a>
        )}
      </div>
    </article>
  );
}
