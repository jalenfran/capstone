import { cn } from "@/lib/utils";

interface SegmentedProps<T extends string> {
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  label: string;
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
            onClick={() => onChange(option.value)}
            className={cn(
              "flex-1 rounded-[4px] px-2 py-2 text-[12px] font-medium",
              "min-h-9 transition-colors duration-100",
              active
                ? "bg-overlay text-text shadow-[inset_0_0_0_1px_var(--color-line-strong)]"
                : "text-subtle hover:text-muted",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
