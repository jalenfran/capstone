import { ArrowUp } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { askQuestion as ask } from "@/lib/router";
import { cn } from "@/lib/utils";
import { EXAMPLES } from "./content";
import { prefersReducedMotion } from "./motion";

/**
 * Cycles the example questions inside the empty box, one whole question at a
 * time, so the hero always shows something to ask. It stops the moment the
 * visitor engages.
 */
function useRotatingExample(active: boolean): number {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    if (!active || prefersReducedMotion()) return;
    const timer = window.setInterval(() => setIndex((i) => (i + 1) % EXAMPLES.length), 3600);
    return () => window.clearInterval(timer);
  }, [active]);
  return index;
}

interface AskBoxProps {
  size?: "lg" | "md";
  showExamples?: boolean;
  className?: string;
}

export function AskBox({ size = "lg", showExamples = true, className }: AskBoxProps) {
  const id = useId();
  const [value, setValue] = useState("");
  const [focused, setFocused] = useState(false);
  const idle = !focused && value === "";
  const example = useRotatingExample(idle);
  const lg = size === "lg";

  return (
    <div className={className}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          ask(value);
        }}
        className={cn(
          "group relative flex items-center gap-2 rounded-[14px] border bg-surface/90 p-2",
          "border-line-strong shadow-[0_24px_60px_-28px_rgba(0,0,0,0.9)] backdrop-blur-[2px]",
          "transition-[border-color,box-shadow] duration-300",
          "focus-within:border-accent focus-within:shadow-[0_24px_70px_-24px_color-mix(in_oklch,var(--color-accent)_45%,transparent)]",
        )}
      >
        <label htmlFor={id} className="sr-only">
          Ask a question about Columbus
        </label>
        <input
          id={id}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          placeholder={idle ? "" : "Ask about a street, a rezoning, a restaurant…"}
          autoComplete="off"
          className={cn(
            "min-w-0 flex-1 bg-transparent px-3 text-text caret-accent outline-none placeholder:text-subtle",
            lg ? "h-12 text-lg" : "h-11 text-base",
          )}
        />
        {idle && (
          <span
            key={example}
            aria-hidden
            className={cn(
              "example-swap pointer-events-none absolute inset-y-0 left-5 right-20 flex items-center truncate text-subtle",
              lg ? "text-lg" : "text-base",
            )}
          >
            {EXAMPLES[example]}
          </span>
        )}
        <button
          type="submit"
          aria-label="Ask"
          className={cn(
            "flex shrink-0 items-center justify-center rounded-[10px] bg-accent text-bg",
            "transition-[background-color,transform] duration-200 hover:bg-accent-hover active:scale-95",
            lg ? "h-12 w-12" : "h-11 w-11",
          )}
        >
          <ArrowUp className="h-5 w-5" strokeWidth={2.5} />
        </button>
      </form>

      {showExamples && (
        <ul className="mt-4 flex flex-wrap gap-2" aria-label="Example questions">
          {EXAMPLES.slice(1, 4).map((q) => (
            <li key={q}>
              <button
                type="button"
                onClick={() => ask(q)}
                className={cn(
                  "min-h-11 rounded-full border border-line px-4 text-left text-sm text-muted",
                  "transition-colors duration-200 hover:border-accent hover:bg-accent-dim hover:text-text",
                )}
              >
                {q}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
