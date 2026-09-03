import { cn } from "@/lib/utils";
import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary" | "ghost";
type Size = "sm" | "md";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  children: ReactNode;
}

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-accent text-bg font-medium hover:bg-accent-hover active:bg-accent " +
    "disabled:bg-line-strong disabled:text-subtle",
  secondary:
    "bg-raised text-text border border-line hover:border-line-strong " +
    "hover:bg-overlay active:bg-raised disabled:text-subtle",
  ghost:
    "text-muted hover:text-text hover:bg-raised active:bg-overlay " +
    "disabled:text-subtle disabled:hover:bg-transparent",
};

// min-h-11 == 44px, the minimum comfortable tap target.
const SIZES: Record<Size, string> = {
  sm: "h-9 min-h-9 px-3 text-[13px] gap-1.5",
  md: "h-11 min-h-11 px-4 text-sm gap-2",
};

export function Button({
  variant = "secondary",
  size = "md",
  className,
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center rounded-md",
        "transition-colors duration-100",
        "disabled:cursor-not-allowed",
        VARIANTS[variant],
        SIZES[size],
        className,
      )}
      {...props}
    >
      {children}
    </button>
  );
}
