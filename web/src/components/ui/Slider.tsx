import { cn } from "@/lib/utils";

interface SliderProps {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  format?: (value: number) => string;
  hint?: string;
}

export function Slider({
  label,
  value,
  min,
  max,
  step,
  onChange,
  format = (v) => String(v),
  hint,
}: SliderProps) {
  const pct = ((value - min) / (max - min)) * 100;

  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <label className="label-micro text-subtle">{label}</label>
        <span className="tabular text-[12px] text-text">{format(value)}</span>
      </div>

      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-label={label}
        className={cn(
          "h-9 w-full cursor-pointer appearance-none bg-transparent",
          // Track
          "[&::-webkit-slider-runnable-track]:h-1 [&::-webkit-slider-runnable-track]:rounded-full",
          "[&::-moz-range-track]:h-1 [&::-moz-range-track]:rounded-full [&::-moz-range-track]:bg-line",
          // Thumb — 16px visual, but the 36px input height keeps the hit area comfortable
          "[&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:mt-[-6px]",
          "[&::-webkit-slider-thumb]:h-4 [&::-webkit-slider-thumb]:w-4",
          "[&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-text",
          "[&::-webkit-slider-thumb]:border-2 [&::-webkit-slider-thumb]:border-bg",
          "[&::-webkit-slider-thumb]:transition-transform",
          "hover:[&::-webkit-slider-thumb]:scale-110",
          "active:[&::-webkit-slider-thumb]:scale-95",
          "[&::-moz-range-thumb]:h-4 [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:border-2",
          "[&::-moz-range-thumb]:border-bg [&::-moz-range-thumb]:bg-text [&::-moz-range-thumb]:rounded-full",
        )}
        style={{
          // Filled portion of the track, drawn with the accent.
          background: `linear-gradient(to right,
            var(--color-accent) 0%, var(--color-accent) ${pct}%,
            var(--color-line) ${pct}%, var(--color-line) 100%)`,
          backgroundSize: "100% 4px",
          backgroundPosition: "0 center",
          backgroundRepeat: "no-repeat",
        }}
      />

      {hint && <p className="text-[11px] leading-snug text-subtle">{hint}</p>}
    </div>
  );
}
