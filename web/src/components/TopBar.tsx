import { cn } from "@/lib/utils";
import type { IndexStatus } from "@/types";

type Health = "ok" | "degraded" | "down" | "unknown";

function health(status: IndexStatus | null): { state: Health; label: string } {
  if (!status) return { state: "unknown", label: "Connecting" };
  if (status.error) return { state: "down", label: "API error" };
  if (!status.elasticsearch.reachable) return { state: "down", label: "Search offline" };
  if (!status.index.exists) return { state: "degraded", label: "No index" };
  if (!status.llm) return { state: "degraded", label: "No model" };
  return { state: "ok", label: "Ready" };
}

const DOT: Record<Health, string> = {
  ok: "bg-accent",
  degraded: "bg-alert",
  down: "bg-alert",
  unknown: "bg-subtle",
};

export function TopBar({ status }: { status: IndexStatus | null }) {
  const { state, label } = health(status);

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-line bg-surface px-5">
      <div className="flex items-baseline gap-2.5">
        <span className="text-[13px] font-semibold tracking-[-0.01em] text-text">
          Cite Columbus
        </span>
        <span className="label-micro text-subtle">Civic search</span>
      </div>

      <div className="flex items-center gap-2" role="status" aria-live="polite">
        <span
          aria-hidden
          className={cn(
            "h-1.5 w-1.5 rounded-full",
            DOT[state],
            state === "unknown" && "animate-pulse",
          )}
        />
        <span className="label-micro text-subtle">{label}</span>
      </div>
    </header>
  );
}
