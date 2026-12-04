import { cn } from "@/lib/utils";
import type { Tier } from "@/types";

/**
 * The most important two millimetres of the interface.
 *
 * Note what does the work: a monospaced uppercase label plus the weight of the
 * mark. Official is a 3px blue bar; community is a 1px coral bar. Colour
 * reinforces that, so the distinction survives greyscale and colour-blindness.
 * Amber is reserved for alerts and is not a community colour.
 */
export function TierBadge({ tier, className }: { tier: Tier; className?: string }) {
  const official = tier === "official";
  return (
    <span
      className={cn(
        "label-micro inline-flex items-center gap-1.5",
        official ? "text-accent" : "text-community",
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          "inline-block h-2.5 rounded-full",
          official ? "w-[3px] bg-accent" : "w-px bg-community",
        )}
      />
      {official ? "Official record" : "Community opinion"}
    </span>
  );
}
