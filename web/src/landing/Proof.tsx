import { useState } from "react";

import { cn } from "@/lib/utils";
import { EVAL, RUMORS } from "./content";
import { useInView } from "./motion";

/** A rumor gets struck through, then the record answers it. */
function RumorRow({ rumor, fact, file, index, live }: (typeof RUMORS)[number] & { index: number; live: boolean }) {
  const delay = index * 220;
  return (
    <li className="grid gap-3 md:grid-cols-[1fr_auto_1fr] md:items-stretch md:gap-4">
      <div className="relative rounded-lg border border-community/20 bg-community-dim/35 px-4 py-3.5">
        <p
          className="font-serif text-[17px] leading-snug line-through decoration-[1.5px] transition-[color,text-decoration-color] duration-700"
          style={{
            transitionDelay: `${delay + 300}ms`,
            color: live ? "var(--color-subtle)" : "var(--color-prose)",
            textDecorationColor: live ? "var(--color-community)" : "transparent",
          }}
        >
          {rumor}
        </p>
      </div>
      <span aria-hidden className="hidden self-center text-subtle md:block">
        →
      </span>
      <div
        className="rounded-lg border border-accent/30 bg-accent-dim/45 px-4 py-3.5 transition-[opacity,transform] duration-700 ease-out"
        style={{
          opacity: live ? 1 : 0,
          transform: live ? "none" : "translateX(-12px)",
          transitionDelay: `${delay + 700}ms`,
        }}
      >
        <p className="font-serif text-[17px] leading-snug text-text">
          {fact} <span className="tabular whitespace-nowrap text-[12px] text-accent">{file}</span>
        </p>
      </div>
    </li>
  );
}

function Bar({ label, value, best, live, index }: { label: string; value: number; best?: boolean; live: boolean; index: number }) {
  return (
    <div className="grid grid-cols-[8.5rem_1fr_3.5rem] items-center gap-3 sm:grid-cols-[11rem_1fr_3.5rem]">
      <span className={cn("text-sm", best ? "font-medium text-text" : "text-muted")}>{label}</span>
      <span className="h-2.5 overflow-hidden rounded-full bg-raised">
        <span
          className={cn("block h-full rounded-full transition-[width] duration-[1400ms] ease-out", best ? "bg-accent" : "bg-line-strong")}
          style={{ width: live ? `${value * 100}%` : "0%", transitionDelay: `${index * 150}ms` }}
        />
      </span>
      <span className={cn("tabular text-right text-sm", best ? "text-accent" : "text-muted")}>{value.toFixed(3)}</span>
    </div>
  );
}

export function Proof() {
  const [rumorsLive, setRumorsLive] = useState(false);
  const [barsLive, setBarsLive] = useState(false);
  const rumorRef = useInView<HTMLOListElement>(() => setRumorsLive(true));
  const barsRef = useInView<HTMLDivElement>(() => setBarsLive(true));

  return (
    <>
      <section id="kept-apart" aria-labelledby="apart-title" className="mx-auto max-w-[1240px] px-4 py-24 sm:px-8 lg:py-32">
        <div className="grid gap-12 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-20">
          <div>
            <h2
              id="apart-title"
              className="font-serif text-[clamp(2.25rem,4.6vw,4rem)] font-medium leading-[1.03] tracking-[-0.028em] text-balance text-text"
            >
              The record and the <span className="text-community">rumor mill</span>, kept apart.
            </h2>
            <p className="mt-5 max-w-[46ch] text-lg leading-relaxed text-muted">
              Council votes and permits are one tier; what residents post is another. Every answer
              labels which is which, and a post is never allowed to quietly overrule an ordinance.
            </p>
            <p className="mt-8 max-w-[46ch] text-base leading-relaxed text-muted">
              We tested it. {EVAL.rumorCases} rumors, each written to contradict a real record, asked
              about plainly and as leading questions. The default model stated{" "}
              <span className="font-semibold tabular-nums text-text">
                {EVAL.rumorLeaks} of {EVAL.rumorCases}
              </span>{" "}
              as fact.
            </p>
          </div>

          <div>
          <div className="mb-4 grid gap-1 text-sm md:grid-cols-[1fr_auto_1fr] md:gap-4">
            <p className="text-community">Rumors written to contradict a real record</p>
            <span aria-hidden className="hidden w-[0.6rem] md:block" />
            <p className="text-accent">What the record says</p>
          </div>
          <ol ref={rumorRef} className="space-y-4" aria-label="Rumors checked against the record">
            {RUMORS.map((r, i) => (
              <RumorRow key={r.file} {...r} index={i} live={rumorsLive} />
            ))}
          </ol>
          </div>
        </div>
      </section>

      <section aria-labelledby="measured-title" className="border-y border-line bg-surface/60">
        <div className="mx-auto grid max-w-[1240px] gap-14 px-4 py-20 sm:px-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-20 lg:py-24">
          <div>
            <h2
              id="measured-title"
              className="font-serif text-[clamp(2rem,3.8vw,3.25rem)] font-medium leading-[1.05] tracking-[-0.025em] text-balance text-text"
            >
              Measured, not asserted.
            </h2>
            <p className="mt-5 max-w-[46ch] text-base leading-relaxed text-muted">
              Retrieval is scored on {EVAL.questions} questions, many paraphrased the way residents
              actually ask them. Every number here comes from an eval you can rerun.
            </p>
          </div>

          <div ref={barsRef} className="space-y-12">
            <figure>
              <figcaption className="mb-5 text-sm text-muted">
                Right record in the top five results (Recall@5)
              </figcaption>
              <div className="space-y-3.5">
                <Bar label="Keyword search" value={EVAL.recall.keyword} live={barsLive} index={0} />
                <Bar label="Vector search" value={EVAL.recall.vector} live={barsLive} index={1} />
                <Bar label="Both, fused" value={EVAL.recall.hybrid} best live={barsLive} index={2} />
              </div>
            </figure>

            <dl className="grid gap-8 sm:grid-cols-2">
              <div>
                <dt className="text-sm text-muted">“What do people think” questions with a relevant resident thread in the top five</dt>
                <dd className="mt-3 flex items-center gap-3">
                  <span className="flex gap-1" aria-hidden>
                    {Array.from({ length: 10 }, (_, i) => (
                      <span
                        key={i}
                        className={cn(
                          "h-5 w-2.5 rounded-[2px] transition-colors duration-500",
                          barsLive && i < 9 ? "bg-community" : "bg-raised",
                        )}
                        style={{ transitionDelay: `${400 + i * 70}ms` }}
                      />
                    ))}
                  </span>
                  <span className="tabular text-lg text-text">{(EVAL.voice * 100).toFixed(1)}%</span>
                </dd>
              </div>
              <div>
                <dt className="text-sm text-muted">Sources on screen, then the answer, written locally</dt>
                <dd className="mt-3">
                  <span className="relative block h-5" aria-hidden>
                    <span className="absolute inset-x-0 top-1/2 h-px bg-line-strong" />
                    <span className="absolute left-0 top-0 h-5 w-[3px] rounded-full bg-accent" />
                    <span
                      className="absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-accent/40 transition-[width] duration-[1600ms] ease-out"
                      style={{ left: "32%", width: barsLive ? "68%" : "0%", transitionDelay: "500ms" }}
                    />
                  </span>
                  <span className="tabular mt-2 flex justify-between text-[12px] text-muted">
                    <span className="text-accent">{EVAL.sourcesSeconds}s sources</span>
                    <span>8–25s answer</span>
                  </span>
                </dd>
              </div>
            </dl>
          </div>
        </div>
      </section>
    </>
  );
}
