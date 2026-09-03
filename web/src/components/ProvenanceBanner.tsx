import { AlertTriangle, Info } from "lucide-react";

interface ProvenanceBannerProps {
  official: number;
  community: number;
}

/**
 * States the evidential basis of the answer in words.
 *
 * The amber case is the only place in the application that uses the alert
 * colour, and it earns it: an answer resting solely on resident opinion is a
 * genuinely different kind of claim from one backed by an ordinance, and the
 * reader has to know that without reading the citations.
 */
export function ProvenanceBanner({ official, community }: ProvenanceBannerProps) {
  if (community > 0 && official === 0) {
    return (
      <div className="flex gap-3 rounded-md border border-alert/30 bg-alert-dim px-4 py-3">
        <AlertTriangle className="mt-px h-4 w-4 shrink-0 text-alert" strokeWidth={2} />
        <p className="text-[12px] leading-relaxed text-muted">
          This answer rests <strong className="font-medium text-text">only on community opinion</strong>.
          No official city record matched. Treat it as hearsay until you can confirm it
          against the record.
        </p>
      </div>
    );
  }

  if (community > 0 && official > 0) {
    return (
      <div className="flex gap-3 rounded-md border border-line bg-surface px-4 py-3">
        <Info className="mt-px h-4 w-4 shrink-0 text-subtle" strokeWidth={2} />
        <p className="text-[12px] leading-relaxed text-muted">
          Drawn from <strong className="tabular font-medium text-text">{official}</strong> official
          record{official === 1 ? "" : "s"} and{" "}
          <strong className="tabular font-medium text-text">{community}</strong> community
          post{community === 1 ? "" : "s"}. Community posts are residents&rsquo; opinions, not
          the city&rsquo;s decisions.
        </p>
      </div>
    );
  }

  return null;
}
