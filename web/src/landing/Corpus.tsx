import { useEffect, useState } from "react";

import { SOURCE_ORDER, sourceSwatch } from "@/lib/sources";
import { cn } from "@/lib/utils";
import { SOURCE_LABEL } from "./content";

const NUMBER_WORD = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
import { easeOut, prefersReducedMotion, useInView } from "./motion";

/** Counts up from zero once, when the number first scrolls into view. */
function useCountUp(target: number, live: boolean, ms = 1400) {
  const [value, setValue] = useState(0);
  const reduced = prefersReducedMotion();
  useEffect(() => {
    if (!live || reduced) return;
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / ms);
      setValue(Math.round(target * easeOut(t)));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, live, ms, reduced]);
  return reduced && live ? target : value;
}

export function Corpus({ counts, live: isLive }: { counts: Record<string, number>; live: boolean }) {
  const [inView, setInView] = useState(false);
  const ref = useInView<HTMLDivElement>(() => setInView(true));
  const total = SOURCE_ORDER.reduce((sum, s) => sum + (counts[s] ?? 0), 0);
  const shown = useCountUp(total, inView);
  const sourceCount = SOURCE_ORDER.filter((s) => counts[s]).length;

  return (
    <section aria-labelledby="corpus-title" className="mx-auto max-w-[1240px] px-4 py-24 sm:px-8 lg:py-28">
      <div ref={ref}>
        <h2
          id="corpus-title"
          className="font-serif text-[clamp(2.25rem,5vw,4.25rem)] font-medium leading-[1.02] tracking-[-0.028em] text-text"
        >
          <span className="font-sans font-medium tabular-nums tracking-[-0.04em]">{shown.toLocaleString()}</span> passages,
          <br />
          {NUMBER_WORD[sourceCount] ?? sourceCount} sources.
        </h2>
        <p className="mt-4 max-w-[56ch] text-base leading-relaxed text-muted">
          {isLive ? "Read live from the index running on this machine. " : "As of the last index. "}
          Everything stays local: Elasticsearch in Docker, the models in Ollama, no API keys.
        </p>

        <div className="mt-12 flex h-4 gap-[3px]" role="img" aria-label={`${total} passages by source`}>
          {SOURCE_ORDER.map((s, i) =>
            counts[s] ? (
              <span
                key={s}
                className={cn("min-w-[4px] rounded-[3px] transition-[flex-grow] duration-[1400ms] ease-out", sourceSwatch(s))}
                style={{ flexGrow: inView ? counts[s] : 0, flexBasis: 0, transitionDelay: `${i * 90}ms` }}
              />
            ) : null,
          )}
        </div>

        <dl className="mt-8 grid grid-cols-1 gap-x-8 gap-y-4 sm:grid-cols-3 lg:grid-cols-4">
          {SOURCE_ORDER.map((s) => (
            <div key={s} className="flex items-baseline justify-between gap-3 border-t border-line pt-3">
              <dt className="flex min-w-0 items-center gap-2 text-sm text-muted">
                <span aria-hidden className={cn("h-2 w-2 shrink-0 rounded-full", sourceSwatch(s))} />
                <span className="truncate">{SOURCE_LABEL[s]}</span>
              </dt>
              <dd className="tabular text-sm text-text">{(counts[s] ?? 0).toLocaleString()}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
