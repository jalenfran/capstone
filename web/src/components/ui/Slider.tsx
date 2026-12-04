import { useId } from "react";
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
  disabled?: boolean;
  /** Track colours, as CSS values: the filled part and the rest. */
  fill?: string;
  rest?: string;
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
  disabled = false,
  fill = "var(--color-accent)",
  rest = "var(--color-line)",
}: SliderProps) {
  const id = useId();
  const pct = ((value - min) / (max - min)) * 100;

  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="label-section text-subtle">
          {label}
        </label>
        <span className="tabular text-[13px] text-text">{format(value)}</span>
      </div>

      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value))}
        className={cn(
          "h-11 w-full cursor-pointer appearance-none bg-transparent",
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
          // Filled portion of the track, then the rest.
          background: `linear-gradient(to right,
            ${fill} 0%, ${fill} ${pct}%,
            ${rest} ${pct}%, ${rest} 100%)`,
          backgroundSize: "100% 4px",
          backgroundPosition: "0 center",
          backgroundRepeat: "no-repeat",
        }}
      />

      {hint && <p className="text-[13px] leading-relaxed text-muted">{hint}</p>}
    </div>
  );
}
