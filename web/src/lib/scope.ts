import type { SegmentTone } from "@/components/ui/Segmented";
import type { Tier } from "@/types";

/** Which tiers a scope selection maps to. `null` means "no filter". */
export type Scope = "all" | "official" | "community";

export const SCOPE_TO_TIERS: Record<Scope, Tier[] | null> = {
  all: null,
  official: ["official"],
  community: ["community"],
};

export const SCOPE_OPTIONS: { value: Scope; label: string; tone: SegmentTone }[] = [
  { value: "all", label: "All", tone: "neutral" },
  { value: "official", label: "Official", tone: "accent" },
  { value: "community", label: "Community", tone: "community" },
];
