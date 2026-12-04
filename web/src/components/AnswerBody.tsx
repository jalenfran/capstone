import { Fragment, useMemo } from "react";
import { cn } from "@/lib/utils";
import type { Tier } from "@/types";

/**
 * Minimal, deliberately-not-a-markdown-library renderer.
 *
 * The model emits a narrow, predictable subset: paragraphs, `-`/`*` bullets,
 * `**bold**`, and `[n]` citation markers. Pulling in a full markdown parser to
 * handle that would mean shipping an HTML sanitizer too, because this text is
 * generated from untrusted retrieved documents. Rendering the subset into React
 * elements means there is no `dangerouslySetInnerHTML` anywhere in the app and
 * no injection surface to get wrong.
 *
 * Citation markers become anchors that scroll the matching source card into
 * view, which is the whole point of numbering them. Each chip wears its
 * source's tier colour, so a reader can see which sentences lean on resident
 * posts without leaving the answer.
 */

const TOKEN = /(\*\*[^*]+\*\*|\[\d+\])/g;

interface InlineProps {
  text: string;
  tiers: Record<number, Tier>;
  onCite?: () => void;
}

function Inline({ text, tiers, onCite }: InlineProps) {
  const parts = useMemo(() => text.split(TOKEN).filter(Boolean), [text]);

  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith("**") && part.endsWith("**")) {
          return (
            <strong key={i} className="font-semibold text-text">
              {part.slice(2, -2)}
            </strong>
          );
        }

        const citation = /^\[(\d+)\]$/.exec(part);
        if (citation) {
          const n = citation[1];
          const community = tiers[Number(n)] === "community";
          return (
            <a
              key={i}
              href={`#citation-${n}`}
              onClick={(e) => {
                e.preventDefault();
                // On narrow screens the sources live in a closed drawer; open it
                // first, then scroll once it has become visible.
                onCite?.();
                requestAnimationFrame(() =>
                  document.getElementById(`citation-${n}`)?.scrollIntoView({
                  behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
                    ? "auto"
                    : "smooth",
                  block: "center",
                }),
                );
              }}
              className={cn(
                "tabular mx-0.5 inline-flex h-6 min-w-6 items-center justify-center",
                "rounded-[3px] px-1 align-middle text-[13px] font-medium transition-colors",
                community
                  ? "bg-community-dim text-community hover:bg-community hover:text-bg"
                  : "bg-accent-dim text-accent hover:bg-accent hover:text-bg",
              )}
              aria-label={`Jump to ${community ? "community" : "official"} source ${n}`}
            >
              {n}
            </a>
          );
        }

        return <Fragment key={i}>{part}</Fragment>;
      })}
    </>
  );
}

type Segment =
  | { kind: "heading"; text: string }
  | { kind: "para"; text: string }
  | { kind: "list"; items: string[] };

const BULLET = /^\s*[-*•]\s+/;
const HEADING = /^\*\*([^*]+)\*\*:?\s*$/;

/**
 * Split the answer into headings, paragraphs and lists, line by line.
 *
 * The model does not keep lists in their own paragraph: it writes a bold
 * heading, a lead-in sentence and the bullets in one block. Classifying whole
 * blocks turned those into a paragraph with literal asterisks in it, so each
 * line is classified on its own and consecutive lines of a kind are merged.
 */
function segment(text: string): Segment[] {
  // "[6] ." -> "[6]." : the model often spaces the full stop off a citation.
  const tidy = text.replace(/\]\s+([.,;:!?])/g, "]$1");
  const out: Segment[] = [];

  for (const block of tidy.split(/\n{2,}/)) {
    // A blank line always starts a new paragraph; a single newline continues one.
    let fresh = true;
    for (const raw of block.split("\n")) {
      const line = raw.trim();
      if (!line) continue;
      const prev = out[out.length - 1];
      const heading = HEADING.exec(line);

      if (heading) {
        out.push({ kind: "heading", text: heading[1].replace(/:$/, "") });
      } else if (BULLET.test(line)) {
        const item = line.replace(BULLET, "");
        if (prev?.kind === "list") prev.items.push(item);
        else out.push({ kind: "list", items: [item] });
      } else if (prev?.kind === "para" && !fresh) {
        prev.text += ` ${line}`;
      } else {
        out.push({ kind: "para", text: line });
      }
      fresh = false;
    }
  }
  return out;
}

// The model's own section headings name the tiers; colour them to match.
function headingTone(text: string): string {
  if (/community|resident/i.test(text)) return "text-community";
  if (/official|record/i.test(text)) return "text-accent";
  return "text-text";
}

interface AnswerBodyProps {
  text: string;
  streaming: boolean;
  /** Citation number to tier; unknown numbers render as official. */
  tiers: Record<number, Tier>;
  onCite?: () => void;
}

export function AnswerBody({ text, streaming, tiers, onCite }: AnswerBodyProps) {
  const segments = useMemo(() => segment(text), [text]);

  return (
    <div className="reading max-w-[66ch] space-y-4">
      {segments.map((seg, i) => {
        const caret = streaming && i === segments.length - 1 && "caret";

        if (seg.kind === "heading") {
          return (
            <h2
              key={i}
              className={cn(
                "pt-2 font-sans text-[13px] font-semibold uppercase tracking-[0.08em]",
                headingTone(seg.text),
                caret,
              )}
            >
              {seg.text}
            </h2>
          );
        }

        if (seg.kind === "list") {
          return (
            <ul key={i} className="space-y-2">
              {seg.items.map((item, j) => (
                <li key={j} className="flex gap-2.5">
                  <span aria-hidden className="mt-[0.65em] h-1.5 w-1.5 shrink-0 rounded-full bg-subtle" />
                  <span className={cn(j === seg.items.length - 1 && caret)}>
                    <Inline text={item} tiers={tiers} onCite={onCite} />
                  </span>
                </li>
              ))}
            </ul>
          );
        }

        return (
          <p key={i} className={cn(caret)}>
            <Inline text={seg.text} tiers={tiers} onCite={onCite} />
          </p>
        );
      })}
    </div>
  );
}
