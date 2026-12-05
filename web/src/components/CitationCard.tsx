import { ArrowUpRight } from "lucide-react";
import { TierBadge } from "@/components/ui/TierBadge";
import { sourceSwatch } from "@/lib/sources";
import { cn } from "@/lib/utils";
import type { Citation } from "@/types";

const SOURCE_LINK_LABEL: Record<string, string> = {
  legistar: "View on Legistar",
  coldata: "View the case",
  permits: "View the permit",
  liquor: "View on Legistar",
  inspections: "View inspections",
  violations: "View the inspection",
  zoning_code: "Read the code",
  commissions: "View the listing",
  reddit: "Read the thread",
};

const SOURCE_NAME: Record<string, string> = {
  legistar: "Columbus City Council",
  coldata: "Columbus Open Data",
  permits: "Building permits",
  liquor: "Liquor permits",
  inspections: "Columbus Public Health",
  violations: "Columbus Public Health",
  zoning_code: "Columbus City Code",
  commissions: "Area commissions",
  reddit: "Reddit",
};

/**
 * Hosts each source's records live on. Citation URLs come from ingested data --
 * Reddit's are built from a permalink a third-party archive supplied -- so a
 * link is shown only if it is https and, for a known source, on that source's
 * host. Sources not listed here only need https, so a new source still links.
 */
const SOURCE_HOSTS: Record<string, string[]> = {
  legistar: ["columbus.legistar.com"],
  liquor: ["columbus.legistar.com"],
  coldata: ["ca.columbus.gov"],
  permits: ["ca.columbus.gov"],
  inspections: ["col-eco-prod.envisionconnect.com"],
  commissions: ["opendata.columbus.gov", "www.columbus.gov", "columbus.gov"],
  reddit: ["www.reddit.com", "old.reddit.com", "reddit.com"],
};

function safeUrl(raw: string, source: string): string | null {
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username || url.password) return null;
  const hosts = SOURCE_HOSTS[source];
  if (hosts && !hosts.includes(url.hostname)) return null;
  // A bare host (e.g. a Reddit post with no permalink) links nowhere useful.
  // Some sources route in the fragment (food inspections: "/#/pa1/detail/...").
  if (url.pathname === "/" && !url.search && !url.hash) return null;
  return url.href;
}

export function CitationCard({ citation }: { citation: Citation }) {
  const official = citation.tier === "official";
  const meta = [citation.file_number, citation.status, citation.date].filter(Boolean);
  const href = citation.url ? safeUrl(citation.url, citation.source) : null;

  return (
    <article
      id={`citation-${citation.number}`}
      className={cn(
        "group relative scroll-mt-4 bg-surface transition-colors duration-100",
        "hover:bg-raised",
        // Rule weight is the tier signal. Official is a 2px blue rule;
        // community is a 1px coral rule, readable without the colour.
        official ? "border-l-2 border-l-accent" : "border-l border-l-community",
      )}
    >
      <div className="p-4">
        <div className="flex items-center justify-between gap-2">
          <TierBadge tier={citation.tier} />
          <span className="tabular text-[12px] text-muted">[{citation.number}]</span>
        </div>

        <h3 className="mt-2.5 text-sm font-medium leading-snug text-pretty text-text">
          {citation.title}
        </h3>

        <p className="mt-1 flex items-center gap-2 text-[13px] text-muted">
          <span aria-hidden className={cn("h-2 w-2 shrink-0 rounded-full", sourceSwatch(citation.source))} />
          {SOURCE_NAME[citation.source] ?? citation.source}
        </p>

        {meta.length > 0 && (
          <p className="tabular mt-2 text-[12px] text-muted">{meta.join(" · ")}</p>
        )}

        <p className="mt-2.5 line-clamp-3 text-sm leading-relaxed text-muted">
          {citation.snippet}
        </p>

        {href && (
          <a
            href={href}
            target="_blank"
            rel="noreferrer noopener"
            className={cn(
              "mt-3 inline-flex min-h-11 items-center gap-1 text-sm font-medium",
              "text-muted underline decoration-line-strong underline-offset-4",
              official
                ? "hover:text-accent hover:decoration-accent"
                : "hover:text-community hover:decoration-community",
              "transition-colors",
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
