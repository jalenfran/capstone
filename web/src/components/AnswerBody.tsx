import { Fragment, useMemo } from "react";
import { cn } from "@/lib/utils";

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
 * view, which is the whole point of numbering them.
 */

const TOKEN = /(\*\*[^*]+\*\*|\[\d+\])/g;

function Inline({ text, onCite }: { text: string; onCite?: () => void }) {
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
                  document
                    .getElementById(`citation-${n}`)
                    ?.scrollIntoView({ behavior: "smooth", block: "center" }),
                );
              }}
              className={cn(
                "tabular mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center",
                "rounded-[3px] bg-accent-dim px-1 align-baseline text-[10px] font-medium",
                "text-accent transition-colors hover:bg-accent hover:text-bg",
              )}
              aria-label={`Jump to source ${n}`}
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

interface AnswerBodyProps {
  text: string;
  streaming: boolean;
  onCite?: () => void;
}

export function AnswerBody({ text, streaming, onCite }: AnswerBodyProps) {
  const blocks = useMemo(() => text.split(/\n{2,}/).filter((b) => b.trim()), [text]);

  return (
    <div className="space-y-4 text-[14px] leading-[1.7] text-muted">
      {blocks.map((block, blockIndex) => {
        const lines = block.split("\n");
        const isList = lines.every((l) => /^\s*[-*]\s+/.test(l));
        const last = blockIndex === blocks.length - 1;

        if (isList) {
          return (
            <ul key={blockIndex} className="space-y-2">
              {lines.map((line, i) => (
                <li key={i} className="flex gap-2.5">
                  <span aria-hidden className="mt-[9px] h-1 w-1 shrink-0 rounded-full bg-line-strong" />
                  <span>
                    <Inline text={line.replace(/^\s*[-*]\s+/, "")} onCite={onCite} />
                  </span>
                </li>
              ))}
            </ul>
          );
        }

        return (
          <p key={blockIndex} className={cn(streaming && last && "caret")}>
            <Inline text={block} onCite={onCite} />
          </p>
        );
      })}
    </div>
  );
}
