import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/Button";

const EXAMPLES = [
  "What parking variances has council granted?",
  "Was anything rezoned to allow apartments?",
  "What do residents say about the ZoneIn rezoning plan?",
  "Are students having problems with off-campus landlords?",
];

export function EmptyState({ onPick }: { onPick: (q: string) => void }) {
  return (
    <div className="max-w-xl">
      <h1 className="font-serif text-[1.875rem] font-medium leading-tight tracking-[-0.02em] text-balance text-text">
        Ask about Columbus
      </h1>
      <p className="mt-3 max-w-[62ch] text-base leading-relaxed text-pretty text-muted">
        Search city council ordinances, zoning decisions, and code enforcement records —
        alongside what residents are saying. Every answer cites the record it came from.
      </p>

      <h2 className="label-section mt-8 text-subtle">Try one</h2>
      {/* Left-aligned stack, not a grid of identical cards: these are varying
          lengths of prose and a grid would force them into ragged boxes. */}
      <ul className="mt-3 space-y-1.5">
        {EXAMPLES.map((example) => (
          <li key={example}>
            <Button
              variant="ghost"
              onClick={() => onPick(example)}
              className="group h-auto min-h-11 w-full justify-start gap-3 px-3 py-2.5 text-left text-sm font-normal leading-snug hover:bg-accent-dim"
            >
              <ArrowRight
                aria-hidden
                className="h-3.5 w-3.5 shrink-0 text-accent transition-transform duration-150 group-hover:translate-x-0.5"
              />
              {example}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
