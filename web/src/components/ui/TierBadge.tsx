import { cn } from "@/lib/utils";
import type { Tier } from "@/types";

/**
 * The most important two millimetres of the interface.
 *
 * Note what does the work: a monospaced uppercase label plus the weight of the
 * left rule. Colour is a reinforcement, not the signal — so the distinction
 * survives greyscale, colour-blindness, and a bad projector, and we never spend
 * a second brand colour on it.
 */
export function TierBadge({ tier, className }: { tier: Tier; className?: string }) {
  const official = tier === "official";
  return (
    <span
      className={cn(
        "label-micro inline-flex items-center gap-1.5",
        official ? "text-accent" : "text-alert",
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          "inline-block h-2.5 w-[3px] rounded-full",
          official ? "bg-accent" : "bg-alert",
        )}
      />
      {official ? "Official record" : "Community opinion"}
    </span>
  );
}
