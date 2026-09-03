import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton rounded-sm", className)} aria-hidden />;
}

/** Placeholder that matches the real citation card's geometry, so the layout
 *  does not jump when content replaces it. */
export function CitationSkeleton() {
  return (
    <div className="border-l-2 border-line bg-surface p-4">
      <Skeleton className="h-2.5 w-28" />
      <Skeleton className="mt-3 h-3.5 w-[85%]" />
      <Skeleton className="mt-2 h-3.5 w-[60%]" />
      <Skeleton className="mt-3 h-2.5 w-40" />
    </div>
  );
}

export function AnswerSkeleton() {
  return (
    <div className="space-y-3" role="status" aria-label="Generating answer">
      <Skeleton className="h-4 w-[92%]" />
      <Skeleton className="h-4 w-[97%]" />
      <Skeleton className="h-4 w-[78%]" />
      <Skeleton className="h-4 w-[88%]" />
      <Skeleton className="h-4 w-[45%]" />
    </div>
  );
}
