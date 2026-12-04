import type { SourceId } from "@/types";

/**
 * One swatch per data source, in a fixed order.
 *
 * The order is not alphabetical: it is the order that keeps neighbouring
 * segments of the corpus bar apart under colour-vision deficiency. A source
 * keeps its colour whether or not its neighbours are present, so the colour
 * follows the source, never its position.
 */
export const SOURCE_ORDER: SourceId[] = [
  "legistar",
  "inspections",
  "commissions",
  "permits",
  "liquor",
  "coldata",
  "reddit",
];

// Written out in full so Tailwind sees every class name.
const SWATCH: Record<SourceId, string> = {
  legistar: "bg-src-legistar",
  inspections: "bg-src-inspections",
  commissions: "bg-src-commissions",
  permits: "bg-src-permits",
  liquor: "bg-src-liquor",
  coldata: "bg-src-coldata",
  reddit: "bg-src-reddit",
};

export function sourceSwatch(source: string): string {
  return SWATCH[source as SourceId] ?? "bg-subtle";
}

export function bySourceOrder(a: string, b: string): number {
  const rank = (s: string) => {
    const i = SOURCE_ORDER.indexOf(s as SourceId);
    return i === -1 ? SOURCE_ORDER.length : i;
  };
  return rank(a) - rank(b);
}
