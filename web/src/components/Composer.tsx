import { ArrowUp, Square } from "lucide-react";
import { useEffect, useRef } from "react";
import { cn } from "@/lib/utils";

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  busy: boolean;
  disabled: boolean;
}

export function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  busy,
  disabled,
}: ComposerProps) {
  const ref = useRef<HTMLTextAreaElement>(null);

  // Grow with content instead of scrolling a two-line box.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  const canSubmit = value.trim().length > 0 && !busy && !disabled;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSubmit) onSubmit();
      }}
      className={cn(
        "flex items-end gap-2 rounded-lg border bg-surface p-2",
        "border-line transition-colors duration-100",
        "focus-within:border-line-strong",
        disabled && "opacity-50",
      )}
    >
      <textarea
        ref={ref}
        rows={1}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          // Enter sends; Shift+Enter is a newline. Standard for a composer.
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            if (canSubmit) onSubmit();
          }
        }}
        placeholder="Ask about zoning, an address, a council decision…"
        aria-label="Your question"
        className={cn(
          "min-h-11 flex-1 resize-none bg-transparent px-2 py-2.5",
          "text-sm leading-relaxed text-text placeholder:text-subtle",
          "outline-none",
        )}
      />

      {busy ? (
        <button
          type="button"
          onClick={onStop}
          aria-label="Stop generating"
          className={cn(
            "flex h-11 w-11 shrink-0 items-center justify-center rounded-md",
            "bg-raised text-muted transition-colors",
            "hover:bg-overlay hover:text-text",
          )}
        >
          <Square className="h-3.5 w-3.5 fill-current" />
        </button>
      ) : (
        <button
          type="submit"
          disabled={!canSubmit}
          aria-label="Ask"
          className={cn(
            "flex h-11 w-11 shrink-0 items-center justify-center rounded-md",
            "transition-colors duration-100",
            canSubmit
              ? "bg-accent text-bg hover:bg-accent-hover"
              : "bg-raised text-subtle cursor-not-allowed",
          )}
        >
          <ArrowUp className="h-4 w-4" strokeWidth={2.5} />
        </button>
      )}
    </form>
  );
}
