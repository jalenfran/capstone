import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * A sidebar that sits inline on wide screens and becomes an off-canvas drawer
 * below its breakpoint, so the question and answer always keep the space.
 *
 * Tailwind only sees class names written out in full, hence the lookup tables
 * instead of building `${bp}:static` strings.
 */
export type Breakpoint = "lg" | "xl";

const INLINE: Record<Breakpoint, { panel: string; hide: string }> = {
  lg: { panel: "lg:static lg:z-auto lg:visible lg:max-w-none lg:translate-x-0", hide: "lg:hidden" },
  xl: { panel: "xl:static xl:z-auto xl:visible xl:max-w-none xl:translate-x-0", hide: "xl:hidden" },
};

interface SidePanelProps {
  side: "left" | "right";
  inlineAt: Breakpoint;
  open: boolean;
  onClose: () => void;
  label: string;
  className?: string;
  children: ReactNode;
}

export function SidePanel({
  side,
  inlineAt,
  open,
  onClose,
  label,
  className,
  children,
}: SidePanelProps) {
  const asideRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    const drawerQuery = inlineAt === "lg" ? "(max-width: 1023px)" : "(max-width: 1279px)";
    const previously = document.activeElement as HTMLElement | null;
    const isDrawer = () => window.matchMedia(drawerQuery).matches;

    if (isDrawer()) {
      asideRef.current?.querySelector<HTMLElement>("button[aria-label='Close panel']")?.focus();
    }

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
        return;
      }
      if (e.key !== "Tab" || !isDrawer()) return;
      const aside = asideRef.current;
      if (!aside) return;
      const nodes = [
        ...aside.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ];
      if (nodes.length === 0) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (isDrawer()) previously?.focus();
    };
  }, [open, onClose, inlineAt]);

  return (
    <>
      <button
        type="button"
        aria-label={`Close ${label}`}
        tabIndex={-1}
        aria-hidden={!open}
        disabled={!open}
        onClick={onClose}
        className={cn(
          "fixed inset-0 z-30 bg-bg/70 transition-opacity duration-200",
          open ? "opacity-100" : "pointer-events-none opacity-0",
          INLINE[inlineAt].hide,
        )}
      />
      <aside
        ref={asideRef}
        aria-label={label}
        className={cn(
          "fixed inset-y-0 z-40 flex max-w-[calc(100vw-48px)] shrink-0 flex-col",
          "transition-[translate,visibility] duration-200",
          side === "left" ? "left-0 border-r" : "right-0 border-l",
          // `invisible` keeps a closed drawer out of the tab order.
          open ? "visible translate-x-0" : side === "left" ? "invisible -translate-x-full" : "invisible translate-x-full",
          INLINE[inlineAt].panel,
          className,
        )}
      >
        {children}
      </aside>
    </>
  );
}

/** Close control shown only while the panel is acting as a drawer. */
export function SidePanelClose({ inlineAt, onClose }: { inlineAt: Breakpoint; onClose: () => void }) {
  return (
    <button
      type="button"
      onClick={onClose}
      aria-label="Close panel"
      className={cn(
        "-mr-2 flex h-11 w-11 items-center justify-center rounded-md text-muted",
        "transition-colors hover:bg-raised hover:text-text",
        INLINE[inlineAt].hide,
      )}
    >
      <X className="h-4 w-4" />
    </button>
  );
}
