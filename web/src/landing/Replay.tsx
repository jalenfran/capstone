import { ArrowRight } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { AnswerBody } from "@/components/AnswerBody";
import { EXAMPLE_ANSWER, EXAMPLE_CITATIONS, EXAMPLE_QUESTION } from "./example";
import { ASK_PATH, navigate } from "@/lib/router";
import { sourceSwatch } from "@/lib/sources";
import { cn } from "@/lib/utils";
import type { SourceId, Tier } from "@/types";
import { SOURCE_LABEL, SOURCE_SHORT } from "./content";
import { clamp, easeInOut, easeOut, range, token, useScrollProgress } from "./motion";

// The scroll distance is split into acts. Each act owns a slice of progress.
const ACT = {
  type: [0.02, 0.12],
  search: [0.12, 0.34],
  cards: [0.27, 0.4],
  answer: [0.4, 0.9],
} as const;

const TIERS: Record<number, Tier> = Object.fromEntries(
  EXAMPLE_CITATIONS.map((c) => [c.number, c.tier]),
);
const OFFICIAL = EXAMPLE_CITATIONS.filter((c) => c.tier === "official").length;
const COMMUNITY = EXAMPLE_CITATIONS.length - OFFICIAL;

interface Mote {
  x: number;
  y: number;
  tx: number;
  ty: number;
  card: number;
  color: string;
  size: number;
  drift: number;
}

function formatDate(iso: string | null) {
  return iso ?? "";
}

function SourceCard({
  citation,
  shown,
  cited,
  innerRef,
}: {
  citation: (typeof EXAMPLE_CITATIONS)[number];
  shown: number;
  cited: boolean;
  innerRef: (el: HTMLElement | null) => void;
}) {
  const official = citation.tier === "official";
  const meta = [citation.file_number, citation.status, formatDate(citation.date)].filter(Boolean);

  return (
    <article
      ref={innerRef}
      style={{
        opacity: shown,
        transform: `translateY(${(1 - shown) * 14}px) scale(${0.97 + shown * 0.03})`,
      }}
      className={cn(
        "relative rounded-md border bg-surface/95 px-2.5 py-2 transition-shadow duration-500 lg:px-4 lg:py-2.5",
        official ? "border-accent/30" : "border-community/40",
        cited &&
          (official
            ? "shadow-[0_0_0_1px_color-mix(in_oklch,var(--color-accent)_55%,transparent),0_12px_32px_-16px_color-mix(in_oklch,var(--color-accent)_60%,transparent)]"
            : "shadow-[0_0_0_1px_color-mix(in_oklch,var(--color-community)_55%,transparent),0_12px_32px_-16px_color-mix(in_oklch,var(--color-community)_60%,transparent)]"),
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2 text-[12px] text-muted lg:text-[13px]">
          <span aria-hidden className={cn("h-2 w-2 shrink-0 rounded-full", sourceSwatch(citation.source))} />
          <span className="truncate lg:hidden">{SOURCE_SHORT[citation.source as SourceId] ?? citation.source}</span>
          <span className="hidden truncate lg:inline">{SOURCE_LABEL[citation.source as SourceId] ?? citation.source}</span>
        </span>
        <span
          className={cn(
            "tabular rounded-[3px] px-1 text-[12px]",
            official ? "bg-accent-dim text-accent" : "bg-community-dim text-community",
          )}
        >
          {citation.number}
        </span>
      </div>
      <h3 className="mt-1 hidden truncate text-sm font-medium leading-snug text-text lg:block">
        {citation.title}
      </h3>
      {meta.length > 0 && (
        <p className="tabular mt-1 hidden truncate text-[12px] text-subtle lg:block">{meta.join(" · ")}</p>
      )}
    </article>
  );
}

export function Replay() {
  const [p, setP] = useState(0);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const answerRef = useRef<HTMLDivElement>(null);
  const linksRef = useRef<SVGSVGElement>(null);
  const cardEls = useRef<(HTMLElement | null)[]>([]);
  const motes = useRef<Mote[]>([]);
  const progress = useRef(0);

  // Particles: a quarter are the six sources' passages and converge on their
  // card; the rest are everything that did not match, and fall away.
  const layout = useCallback(() => {
    const canvas = canvasRef.current;
    const stage = stageRef.current;
    if (!canvas || !stage) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const box = stage.getBoundingClientRect();
    canvas.width = Math.round(box.width * dpr);
    canvas.height = Math.round(box.height * dpr);
    canvas.getContext("2d")?.setTransform(dpr, 0, 0, dpr, 0, 0);

    const targets = cardEls.current.map((el) => {
      const r = el?.getBoundingClientRect();
      return r
        ? { x: r.left - box.left, y: r.top - box.top, w: r.width, h: r.height }
        : { x: box.width * 0.7, y: box.height / 2, w: 200, h: 60 };
    });
    const srcColors = EXAMPLE_CITATIONS.map((c) => token(`--color-src-${c.source}`));
    const all = ["legistar", "inspections", "permits", "liquor", "coldata", "reddit", "commissions"].map(
      (s) => token(`--color-src-${s}`),
    );

    const n = Math.round(Math.min(2600, Math.max(900, (box.width * box.height) / 480)));
    motes.current = Array.from({ length: n }, (_, i) => {
      const matched = i % 4 === 0;
      const card = matched ? (i / 4) % targets.length : -1;
      const t = matched ? targets[card] : null;
      return {
        x: Math.random() * box.width,
        y: Math.random() * box.height,
        tx: t ? t.x + 6 + Math.random() * (t.w - 12) : 0,
        ty: t ? t.y + 6 + Math.random() * (t.h - 12) : 0,
        card,
        color: matched ? srcColors[card] : all[(Math.random() * all.length) | 0],
        size: 1.6 + Math.random() * 1.2,
        drift: Math.random() * Math.PI * 2,
      };
    });
  }, []);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const pr = progress.current;
    const s = easeInOut(range(pr, ...ACT.search));
    const cardsIn = range(pr, ...ACT.cards);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    ctx.clearRect(0, 0, canvas.width / dpr, canvas.height / dpr);

    for (const m of motes.current) {
      let x: number;
      let y: number;
      let alpha: number;
      if (m.card >= 0) {
        x = m.x + (m.tx - m.x) * s;
        y = m.y + (m.ty - m.y) * s;
        alpha = (0.55 + 0.45 * s) * (1 - cardsIn);
      } else {
        // Unmatched passages drift outward and fade as the search narrows.
        x = m.x + Math.cos(m.drift) * 60 * s;
        y = m.y + Math.sin(m.drift) * 60 * s;
        alpha = 0.5 * (1 - s);
      }
      if (alpha <= 0.01) continue;
      ctx.globalAlpha = alpha;
      ctx.fillStyle = m.color;
      ctx.fillRect(x, y, m.size, m.size);
    }
    ctx.globalAlpha = 1;
  }, []);

  const sectionRef = useScrollProgress<HTMLElement>((value) => {
    progress.current = value;
    draw();
    setP((prev) => (Math.abs(prev - value) > 0.0008 || value === 1 || value === 0 ? value : prev));
  });

  useEffect(() => {
    layout();
    draw();
    const resize = new ResizeObserver(() => {
      layout();
      draw();
    });
    if (stageRef.current) resize.observe(stageRef.current);
    return () => resize.disconnect();
  }, [layout, draw]);

  const typed = EXAMPLE_QUESTION.slice(0, Math.round(EXAMPLE_QUESTION.length * range(p, ...ACT.type)));
  const search = range(p, ...ACT.search);
  const remaining = Math.max(EXAMPLE_CITATIONS.length, Math.round(38030 * (1 - easeOut(search))));
  const answerShare = range(p, ...ACT.answer);
  const answer = EXAMPLE_ANSWER.slice(0, Math.round(EXAMPLE_ANSWER.length * answerShare));
  const done = p > 0.92;

  const cited = useMemo(() => new Set([...answer.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1]))), [answer]);

  // Follow the newest line while the answer writes; once it is finished,
  // settle back to the top so the reader sees the whole answer from its start.
  useEffect(() => {
    const el = answerRef.current;
    if (!el) return;
    if (done) el.scrollTo({ top: 0, behavior: "smooth" });
    else el.scrollTop = el.scrollHeight;
  }, [answer, done]);

  // Connectors: each citation chip in the answer draws a line to its source
  // card. Drawn imperatively on an overlay; a new line draws itself in once.
  useLayoutEffect(() => {
    const svg = linksRef.current;
    const stage = stageRef.current;
    const answerEl = answerRef.current;
    if (!svg || !stage || !answerEl) return;
    const wide = window.matchMedia("(min-width: 64rem)").matches;
    const box = stage.getBoundingClientRect();
    const view = answerEl.getBoundingClientRect();
    // Lines leave from the text column's right edge, level with their chip,
    // so they never cross the words of the answer.
    const gutter = (answerEl.querySelector(".reading")?.getBoundingClientRect().right ?? view.right) + 12;
    const latest = new Map<number, DOMRect>();
    if (wide) {
      answerEl.querySelectorAll<HTMLElement>('a[href^="#citation-"]').forEach((chip) => {
        const r = chip.getBoundingClientRect();
        if (r.top < view.top + 4 || r.bottom > view.bottom - 28) return;
        const n = Number(chip.textContent);
        if (!latest.has(n)) latest.set(n, r);
      });
    }
    const seen = new Set<string>();
    latest.forEach((r, n) => {
      const card = cardEls.current[n - 1]?.getBoundingClientRect();
      if (!card) return;
      const x1 = gutter - box.left;
      const y1 = r.top + r.height / 2 - box.top;
      const x2 = card.left - box.left - 4;
      const y2 = card.top + card.height / 2 - box.top;
      const mid = (x1 + x2) / 2;
      const id = `link-${n}`;
      seen.add(id);
      let path = svg.querySelector<SVGPathElement>(`#${id}`);
      if (!path) {
        path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.id = id;
        path.setAttribute("pathLength", "1");
        path.setAttribute("class", "link-draw");
        path.setAttribute("stroke", TIERS[n] === "community" ? "var(--color-community)" : "var(--color-accent)");
        svg.appendChild(path);
      }
      path.setAttribute("d", `M${x1} ${y1}C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`);
    });
    svg.querySelectorAll("path").forEach((path) => {
      if (!seen.has(path.id)) path.remove();
    });
  });

  const status =
    search === 0
      ? "Ready"
      : search < 1
        ? `Searching ${remaining.toLocaleString()} passages`
        : `${EXAMPLE_CITATIONS.length} sources in 0.07s`;

  return (
    <section ref={sectionRef} id="replay" aria-label="A real answer, replayed" className="relative h-[460vh] motion-reduce:h-auto">
      <div ref={stageRef} className="sticky top-0 h-dvh overflow-hidden motion-reduce:relative motion-reduce:h-auto">
        <canvas ref={canvasRef} aria-hidden className="pointer-events-none absolute inset-0 h-full w-full" />
        <svg ref={linksRef} aria-hidden className="pointer-events-none absolute inset-0 z-10 h-full w-full" fill="none" />

        <div className="relative mx-auto grid h-full max-w-[1240px] grid-rows-[auto_auto_1fr] content-start gap-5 px-4 pb-6 pt-20 sm:px-8 lg:grid-cols-[minmax(0,1fr)_400px] lg:grid-rows-[auto_minmax(0,1fr)] lg:gap-x-14 lg:pt-24">
          <header className="lg:col-span-2">
            <h2 className="font-serif text-[clamp(1.75rem,3.4vw,2.75rem)] font-medium leading-[1.06] tracking-[-0.025em] text-balance text-text">
              One question. <span className="text-accent">Seventy milliseconds</span> to the sources.
            </h2>
            <p className="mt-2 max-w-[60ch] text-[15px] leading-relaxed text-muted">
              A real answer, captured from the running system and replayed as you scroll. Nothing
              here is staged.
            </p>
          </header>

          <div className="order-3 flex min-h-0 flex-col gap-4 lg:order-none">
            <div className="flex items-center gap-3 rounded-[12px] border border-line-strong bg-surface/90 px-4 py-3">
              <p className="min-h-[1.6em] flex-1 font-serif text-lg leading-snug text-text sm:text-xl">
                {typed}
                {typed.length < EXAMPLE_QUESTION.length && (
                  <span aria-hidden className="ml-0.5 inline-block h-[1.1em] w-[2px] translate-y-[3px] bg-accent" />
                )}
              </p>
            </div>

            <p className="tabular flex items-center gap-2 text-[12px] text-muted" aria-live="off">
              <span
                aria-hidden
                className={cn(
                  "h-1.5 w-1.5 rounded-full",
                  search >= 1 ? "bg-accent" : search > 0 ? "animate-pulse bg-accent" : "bg-subtle",
                )}
              />
              {status}
              {answerShare > 0 && answerShare < 1 && <span className="text-subtle">· writing the answer</span>}
            </p>

            <div
              ref={answerRef}
              className={cn(
                "min-h-0 flex-1",
                done ? "overflow-y-auto" : "overflow-hidden",
                "[&_.reading]:text-[15px] [&_.reading]:leading-[1.55]",
                done
                  ? "[mask-image:linear-gradient(to_bottom,black_calc(100%-2rem),transparent)]"
                  : "[mask-image:linear-gradient(to_bottom,transparent,black_2rem)]",
              )}
            >
              <div className="pb-2 pt-1">
                {answer && <AnswerBody text={answer} streaming={!done} tiers={TIERS} />}
              </div>
            </div>

            <div
              style={{ opacity: clamp((p - 0.9) * 12) }}
              className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4"
            >
              <p className="text-sm text-muted">
                <strong className="tabular font-medium text-accent">{OFFICIAL}</strong> official records ·{" "}
                <strong className="tabular font-medium text-community">{COMMUNITY}</strong> community post
              </p>
              <button
                type="button"
                tabIndex={done ? 0 : -1}
                onClick={() => navigate(ASK_PATH)}
                className="group inline-flex min-h-11 items-center gap-2 rounded-full bg-accent px-5 text-sm font-medium text-bg transition-colors hover:bg-accent-hover"
              >
                Ask your own
                <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
              </button>
            </div>
          </div>

          <div className="order-2 grid min-h-0 grid-cols-3 content-start gap-1.5 lg:order-none lg:grid-cols-1 lg:gap-2">
            {EXAMPLE_CITATIONS.map((citation, i) => (
              <SourceCard
                key={citation.number}
                citation={citation}
                shown={easeOut(range(p, ACT.cards[0] + i * 0.018, ACT.cards[0] + 0.06 + i * 0.018))}
                cited={cited.has(citation.number)}
                innerRef={(el) => {
                  cardEls.current[i] = el;
                }}
              />
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
