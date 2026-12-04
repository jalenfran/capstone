import { cn } from "@/lib/utils";

export type SegmentTone = "neutral" | "accent" | "community";

// The selected segment takes its option's colour, so the control doubles as
// a key to the tier colours used everywhere else.
const ACTIVE: Record<SegmentTone, string> = {
  neutral: "bg-overlay text-text shadow-[inset_0_0_0_1px_var(--color-line-strong)]",
  accent:
    "bg-accent-dim text-accent shadow-[inset_0_0_0_1px_color-mix(in_oklch,var(--color-accent)_45%,transparent)]",
  community:
    "bg-community-dim text-community shadow-[inset_0_0_0_1px_color-mix(in_oklch,var(--color-community)_45%,transparent)]",
};

interface SegmentedProps<T extends string> {
  options: { value: T; label: string; tone?: SegmentTone }[];
  value: T;
  onChange: (value: T) => void;
  label: string;
  disabled?: boolean;
}

/**
 * A segmented control instead of a radio list: three mutually exclusive scopes
 * read faster as one object than as three separate rows, and it costs a third
 * of the vertical space in a narrow rail.
 */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
  disabled = false,
}: SegmentedProps<T>) {
  return (
    <div role="radiogroup" aria-label={label} className="flex gap-0.5 rounded-md bg-raised p-0.5">
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            role="radio"
            aria-checked={active}
            disabled={disabled}
            onClick={() => onChange(option.value)}
            className={cn(
              "flex-1 rounded-[4px] px-1.5 py-2 text-center text-[13px] font-medium leading-tight",
              "min-h-11 transition-colors duration-100 disabled:cursor-not-allowed",
              active ? ACTIVE[option.tone ?? "neutral"] : "text-muted hover:text-text",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
