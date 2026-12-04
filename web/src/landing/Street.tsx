import { ArrowUpRight } from "lucide-react";
import { useEffect, useRef, type CSSProperties, type ReactNode, type RefObject } from "react";

import { askQuestion as ask } from "@/lib/router";
import { sourceSwatch } from "@/lib/sources";
import { cn } from "@/lib/utils";
import { STREET } from "./content";
import { easeInOut, easeOut, range, useScrollProgress } from "./motion";

/**
 * High Street as a line elevation that draws itself as you scroll, each
 * building wearing a label for one real record. On narrow screens the street
 * pans past instead of shrinking, so the labels stay readable.
 */

// The drawing's viewBox: x 0..1440, y 360..880 (the street line is at y 840).
const VB = { x: 0, y: 360, w: 1440, h: 520 };

// Which group each record's label belongs to, so it appears once it is drawn.
const LABEL_GROUP: Record<string, number> = {
  zoning: 1,
  variance: 1,
  code: 2,
  inspection: 3,
  permit: 5,
  liquor: 6,
  commission: 7,
  reddit: 8,
  // With the restaurant, not with its facade opening: on phones the street has
  // panned past the restaurant by the time the facade opens.
  violation: 3,
};
const GROUPS = 9;

const ink = { fill: "#0e121a", stroke: "var(--color-subtle)", strokeWidth: 1.25, strokeLinejoin: "round" } as const;
const detail = { stroke: "var(--color-line-strong)", strokeWidth: 1, fill: "none" } as const;

function G({ i, children }: { i: number; children: ReactNode }) {
  return (
    <g className="draw" style={{ "--d": `var(--d${i}, 0)` } as CSSProperties}>
      {children}
    </g>
  );
}

function Lamp({ x }: { x: number }) {
  return (
    <g {...detail} stroke="var(--color-subtle)">
      <path d={`M${x} 840V718M${x - 4} 840V830H${x + 4}V840`} />
      <path d={`M${x - 8} 716H${x + 8}L${x + 5} 700H${x - 5}Z`} fill="#141925" />
    </g>
  );
}

function Drawing({ facadeRef }: { facadeRef: RefObject<SVGGElement | null> }) {
  return (
    <svg
      viewBox={`${VB.x} ${VB.y} ${VB.w} ${VB.h}`}
      className="absolute inset-0 h-full w-full"
      aria-hidden
    >
      <defs>
        <pattern id="brick" width="18" height="10" patternUnits="userSpaceOnUse">
          <path d="M0 .5H18M0 5.5H18M9 .5V5.5M0 5.5V10.5" stroke="#1c212b" fill="none" />
        </pattern>
      </defs>

      {/* Downtown on the horizon, the LeVeque Tower among it. */}
      <G i={0}>
        <g fill="var(--color-bg)" stroke="var(--color-line)" strokeWidth={1}>
          <rect x="1060" y="470" width="64" height="370" />
          <rect x="1132" y="512" width="46" height="328" />
          <path d="M1228 840V420H1242V392H1254V370H1262V350H1278V370H1286V392H1298V420H1312V840M1270 350V316" />
          <rect x="1330" y="440" width="74" height="400" />
          <rect x="1410" y="500" width="44" height="340" />
        </g>
        <path d="M0 840.5H1440" stroke="var(--color-subtle)" strokeWidth={1.25} />
        <path d="M0 858.5H1440" stroke="var(--color-line-strong)" />
      </G>

      {/* Rowhouse: the council variance. */}
      <G i={1}>
        <g {...ink}>
          <rect x="40" y="632" width="140" height="208" fill="url(#brick)" />
          <rect x="34" y="622" width="152" height="10" />
        </g>
        <g {...detail}>
          <rect x="58" y="646" width="30" height="44" />
          <rect x="132" y="646" width="30" height="44" />
          <rect x="58" y="714" width="30" height="44" />
          <rect x="132" y="714" width="30" height="44" />
          <rect x="96" y="784" width="28" height="56" />
          <rect x="58" y="786" width="30" height="36" />
        </g>
        <g style={{ opacity: "var(--l-variance, 1)" }}>
        <path d="M58 588L74 622" stroke="var(--color-muted)" />
        <circle cx="74" cy="622" r="3" fill="var(--color-src-legistar)" />
        </g>
      </G>

      {/* Duplex: the code enforcement case. */}
      <G i={2}>
        <g {...ink}>
          <rect x="200" y="690" width="120" height="150" />
          <path d="M192 692L260 630L328 692Z" />
          <circle cx="260" cy="664" r="6" />
        </g>
        <g {...detail}>
          <path d="M260 692V840M196 772H324" />
          <rect x="215" y="702" width="30" height="38" />
          <rect x="275" y="702" width="30" height="38" />
          <rect x="238" y="784" width="16" height="56" />
          <rect x="266" y="784" width="16" height="56" />
        </g>
        <g style={{ opacity: "var(--l-code, 1)" }}>
        <path d="M244 626L258 644" stroke="var(--color-muted)" />
        <circle cx="258" cy="644" r="3" fill="var(--color-src-coldata)" />
        </g>
      </G>

      {/* Restaurant: the food inspection, behind a facade that swings open. */}
      <G i={3}>
        <g {...ink}>
          <rect x="340" y="640" width="240" height="200" />
          <rect x="334" y="632" width="252" height="10" />
        </g>
        <g {...detail}>
          <rect x="384" y="654" width="34" height="44" />
          <rect x="446" y="654" width="34" height="44" />
          <rect x="508" y="654" width="34" height="44" />
        </g>
        <rect x="344" y="738" width="232" height="102" fill="#141925" stroke="var(--color-line-strong)" />
        <g>
          <rect x="356" y="752" width="208" height="76" rx="3" fill="var(--color-surface)" stroke="var(--color-line-strong)" />
          <path d="M357 753.5H563" stroke="var(--color-src-inspections)" strokeWidth={2} />
          <text x="368" y="783" fontSize="16" fill="var(--color-text)" className="font-serif">
            Black Pony Pizza
          </text>
          <text x="368" y="806" fontSize="11" fill="var(--color-muted)">
            Standards Met · PR0056822
          </text>
        </g>
        <g ref={facadeRef} className="facade">
          <rect x="344" y="738" width="232" height="102" fill="#10141c" stroke="var(--color-subtle)" strokeWidth={1.25} />
          <path d="M402 738V840M460 738V840M518 738V840M344 790H576" {...detail} />
        </g>
        <path d="M336 712H584L594 736H326Z" {...ink} stroke="var(--color-src-inspections)" />
        <g style={{ opacity: "var(--l-inspection, 1)" }}>
        <path d="M560 532V712" stroke="var(--color-muted)" />
        <circle cx="560" cy="712" r="3" fill="var(--color-src-inspections)" />
        </g>
      </G>

      <G i={4}>
        <Lamp x={690} />
        <Lamp x={1120} />
        <Lamp x={1316} />
      </G>

      {/* Construction: the building permit. */}
      <G i={5}>
        <g {...ink}>
          <rect x="720" y="680" width="220" height="160" />
          <rect x="716" y="676" width="228" height="6" />
          <rect x="716" y="596" width="228" height="6" />
          <rect x="716" y="516" width="228" height="6" />
        </g>
        <g {...detail}>
          <rect x="734" y="694" width="34" height="46" />
          <rect x="786" y="694" width="34" height="46" />
          <rect x="838" y="694" width="34" height="46" />
          <rect x="890" y="694" width="34" height="46" />
          <rect x="812" y="782" width="36" height="58" />
          <path d="M722 522V596M776 522V596M830 522V596M884 522V596M938 522V596M722 602V676M776 602V676M830 602V676M884 602V676M938 602V676" />
        </g>
        <path
          d="M706 504V680M768 504V680M830 504V680M892 504V680M954 504V680M702 510H958M702 556H958M702 600H958M702 646H958"
          stroke="var(--color-src-permits)"
          fill="none"
          opacity={0.85}
        />
        <g style={{ opacity: "var(--l-permit, 1)" }}>
        <path d="M720 482L768 504" stroke="var(--color-muted)" />
        <circle cx="768" cy="504" r="3" fill="var(--color-src-permits)" />
        </g>
      </G>

      {/* Bar: the liquor permit. */}
      <G i={6}>
        <g {...ink}>
          <rect x="980" y="712" width="120" height="128" />
          <rect x="976" y="704" width="128" height="8" />
        </g>
        <g {...detail}>
          <rect x="992" y="740" width="60" height="56" />
          <rect x="1062" y="792" width="26" height="48" />
        </g>
        <g stroke="var(--color-src-liquor)" strokeWidth={1.25} fill="none">
          <path d="M1010 754H1034L1022 768ZM1022 768V782M1015 782H1029" />
          <rect x="1064" y="724" width="26" height="56" rx="2" />
        </g>
        <g style={{ opacity: "var(--l-liquor, 1)" }}>
        <path d="M930 638L1074 724" stroke="var(--color-muted)" />
        <circle cx="1074" cy="724" r="3" fill="var(--color-src-liquor)" />
        </g>
      </G>

      {/* Civic hall: the area commission. */}
      <G i={7}>
        <g {...ink}>
          <rect x="1204" y="590" width="32" height="70" />
          <path d="M1200 592L1220 540L1240 592Z" />
          <rect x="1148" y="702" width="144" height="138" />
          <path d="M1140 704L1220 642L1300 704Z" />
        </g>
        <g {...detail}>
          <circle cx="1220" cy="678" r="11" />
          <path d="M1166 800V762a8 8 0 0 1 16 0V800ZM1258 800V762a8 8 0 0 1 16 0V800ZM1206 840V812a14 14 0 0 1 28 0V840" />
        </g>
        <g style={{ opacity: "var(--l-commission, 1)" }}>
        <path d="M1100 526L1218 546" stroke="var(--color-muted)" />
        <circle cx="1218" cy="546" r="3" fill="var(--color-src-commissions)" />
        </g>
      </G>

      {/* The zoning code: one rule for the whole street, so it points at the sidewalk. */}
      <G i={1}>
        <g style={{ opacity: "var(--l-zoning, 1)" }}>
        <path d="M40 484H24V840" stroke="var(--color-muted)" fill="none" />
        <circle cx="24" cy="840" r="3" fill="var(--color-src-zoning_code)" />
        </g>
      </G>

      {/* The restaurant's dated inspections; the leader points at its sign. */}
      <G i={3}>
        <g style={{ opacity: "var(--l-violation, 1)" }}>
        <path d="M612 600L568 790" stroke="var(--color-muted)" />
        <circle cx="566" cy="790" r="3" fill="var(--color-src-violations)" />
        </g>
      </G>

      {/* Corner house and its billboard: the resident post. */}
      <G i={8}>
        <g {...ink}>
          <rect x="1340" y="690" width="120" height="150" />
          <rect x="1334" y="682" width="126" height="8" />
          <rect x="1352" y="604" width="84" height="42" />
        </g>
        <g {...detail}>
          <path d="M1372 646V682M1416 646V682" />
          <rect x="1358" y="706" width="30" height="40" />
          <rect x="1368" y="784" width="24" height="56" />
        </g>
        <path d="M1358 618H1408M1358 630H1394" stroke="var(--color-src-reddit)" />
        <g style={{ opacity: "var(--l-reddit, 1)" }}>
        <path d="M1340 446L1394 604" stroke="var(--color-muted)" />
        <circle cx="1394" cy="604" r="3" fill="var(--color-src-reddit)" />
        </g>
      </G>
    </svg>
  );
}

export function Street() {
  const stageRef = useRef<HTMLDivElement>(null);
  const panRef = useRef<HTMLDivElement>(null);
  const facadeRef = useRef<SVGGElement>(null);
  const labelRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // Every stroke draws as one unit length, whatever its real length.
  useEffect(() => {
    panRef.current
      ?.querySelectorAll(".draw :is(path, rect, circle)")
      .forEach((el) => el.setAttribute("pathLength", "1"));
  }, []);

  const sectionRef = useScrollProgress<HTMLElement>((p) => {
    const stage = stageRef.current;
    const pan = panRef.current;
    if (!stage || !pan) return;

    const drawn: number[] = [];
    for (let i = 0; i < GROUPS; i++) {
      const start = 0.04 + i * 0.075;
      const d = easeOut(range(p, start, start + 0.2));
      drawn.push(d);
      stage.style.setProperty(`--d${i}`, d.toFixed(4));
    }

    const open = easeInOut(range(p, 0.6, 0.76));
    facadeRef.current?.style.setProperty("--open", open.toFixed(4));

    // Narrow screens: pan along the street as it draws.
    const overflow = pan.offsetWidth - stage.clientWidth;
    const panX = overflow > 0 ? -overflow * range(p, 0.02, 0.86) : 0;
    pan.style.transform = panX ? `translateX(${panX}px)` : "";

    STREET.forEach((record, i) => {
      const el = labelRefs.current[i];
      if (!el) return;
      const shown = range(drawn[LABEL_GROUP[record.id]], 0.75, 1);
      // While panning, a label shows only while its anchor is on screen, and
      // is nudged at most a little to stay inside the edges.
      const left = el.offsetLeft + panX;
      const anchor = ((record.x - VB.x) / VB.w) * pan.offsetWidth + panX + 16;
      const onScreen = overflow <= 0 || (anchor > 12 && anchor < stage.clientWidth - 12);
      const fitted = Math.min(Math.max(left, 8), stage.clientWidth - el.offsetWidth - 8) - left;
      const nudge = Math.max(-140, Math.min(140, fitted));
      el.style.opacity = String(onScreen ? shown : 0);
      stage.style.setProperty(`--l-${record.id}`, onScreen ? shown.toFixed(3) : "0");
      el.style.pointerEvents = onScreen ? "" : "none";
      el.style.transform = `translate(${nudge}px, ${(1 - shown) * 10}px)`;
      el.tabIndex = onScreen && shown > 0.5 ? 0 : -1;
    });
  });

  return (
    <section ref={sectionRef} id="street" aria-labelledby="street-title" className="relative h-[340vh] motion-reduce:h-auto">
      <div ref={stageRef} className="sticky top-0 flex h-dvh flex-col overflow-hidden pb-8 motion-reduce:relative motion-reduce:h-auto">
        <div className="mx-auto w-full max-w-[1240px] px-4 pt-20 sm:px-8 lg:pt-24">
          <h2
            id="street-title"
            className="max-w-[16ch] font-serif text-[clamp(2.25rem,5vw,4.25rem)] font-medium leading-[1.02] tracking-[-0.028em] text-balance text-text"
          >
            Every building on High Street has a paper trail.
          </h2>
          <p className="mt-4 max-w-[52ch] text-base leading-relaxed text-muted">
            Nine real records from the index, one from each source. Tap any of them to ask about
            it.
          </p>
        </div>

        <div className="relative mt-10 w-full md:mt-auto">
          <div ref={panRef} className="relative aspect-[1440/520] w-full min-w-[1250px] will-change-transform">
            <Drawing facadeRef={facadeRef} />
            {STREET.map((record, i) => (
              <button
                key={record.id}
                ref={(el) => {
                  labelRefs.current[i] = el;
                }}
                type="button"
                onClick={() => ask(record.question)}
                aria-label={`${record.kind}: ${record.detail}. Ask: ${record.question}`}
                style={{
                  left: `${((record.x - VB.x) / VB.w) * 100}%`,
                  top: `${((record.y - VB.y) / VB.h) * 100}%`,
                }}
                className={cn(
                  "group absolute flex h-7 items-center gap-2 whitespace-nowrap rounded-[5px] border bg-surface/95 px-2.5",
                  "text-[12.5px] text-prose shadow-[0_8px_20px_-12px_rgba(0,0,0,0.8)]",
                  "transition-[border-color,background-color] duration-200 hover:bg-raised",
                  record.source === "reddit"
                    ? "border-community/40 hover:border-community"
                    : "border-line-strong hover:border-accent",
                )}
              >
                <span aria-hidden className={cn("h-2 w-2 shrink-0 rounded-[2px]", sourceSwatch(record.source))} />
                <span className={cn("font-medium", record.source === "reddit" && "text-community")}>
                  {record.kind}
                </span>
                <span className="hidden text-subtle md:inline">·</span>
                <span className="hidden text-muted md:inline">{record.detail}</span>
                {record.code && <span className="tabular text-[11.5px] text-subtle">{record.code}</span>}
                <ArrowUpRight
                  aria-hidden
                  className="h-3.5 w-3.5 text-subtle transition-colors group-hover:text-accent"
                />
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
