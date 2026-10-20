import { Segmented } from "@/components/ui/Segmented";
import { Slider } from "@/components/ui/Slider";
import { Skeleton } from "@/components/ui/Skeleton";
import { cn } from "@/lib/utils";
import { SCOPE_OPTIONS, type Scope } from "@/lib/scope";
import type { IndexStatus } from "@/types";

interface StatusRailProps {
  status: IndexStatus | null;
  loading: boolean;
  scope: Scope;
  onScopeChange: (scope: Scope) => void;
  topK: number;
  onTopKChange: (k: number) => void;
  communityWeight: number;
  onCommunityWeightChange: (w: number) => void;
  disabled: boolean;
}

const SOURCE_NAMES: Record<string, string> = {
  legistar: "City Council",
  coldata: "Code enforcement",
  reddit: "Reddit",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="label-micro text-subtle">{title}</h2>
      {children}
    </section>
  );
}

function CorpusBreakdown({ status }: { status: IndexStatus }) {
  const { tiers, sources, chunks } = status.index;
  const official = tiers.official ?? 0;
  const community = tiers.community ?? 0;
  const total = official + community || 1;

  return (
    <div className="space-y-3">
      {/* A single proportional bar reads faster than two numbers, and it makes
          the corpus imbalance — far more official text than community text —
          impossible to miss. That imbalance is a real caveat about the answers. */}
      <div className="flex h-1.5 overflow-hidden rounded-full bg-line" role="img"
           aria-label={`${official} official and ${community} community passages`}>
        <div className="bg-accent" style={{ width: `${(official / total) * 100}%` }} />
        <div className="bg-alert" style={{ width: `${(community / total) * 100}%` }} />
      </div>

      <dl className="space-y-1.5">
        {Object.entries(sources).map(([id, count]) => (
          <div key={id} className="flex items-baseline justify-between gap-3">
            <dt className="truncate text-[12px] text-muted">{SOURCE_NAMES[id] ?? id}</dt>
            <dd className="tabular text-[12px] text-subtle">{count.toLocaleString()}</dd>
          </div>
        ))}
        <div className="flex items-baseline justify-between gap-3 border-t border-line pt-1.5">
          <dt className="text-[12px] font-medium text-text">Total passages</dt>
          <dd className="tabular text-[12px] text-text">{chunks.toLocaleString()}</dd>
        </div>
      </dl>
    </div>
  );
}

export function StatusRail({
  status,
  loading,
  scope,
  onScopeChange,
  topK,
  onTopKChange,
  communityWeight,
  onCommunityWeightChange,
  disabled,
}: StatusRailProps) {
  return (
    <aside
      className={cn(
        "flex w-[264px] shrink-0 flex-col gap-6 overflow-y-auto",
        "border-r border-line bg-surface px-5 py-6",
        disabled && "pointer-events-none opacity-50",
      )}
    >
      <Section title="Scope">
        <Segmented
          label="Which records to search"
          value={scope}
          onChange={onScopeChange}
          options={SCOPE_OPTIONS}
        />
        <p className="text-[11px] leading-snug text-subtle">
          Official records are the city&rsquo;s binding decisions. Community posts are
          residents&rsquo; opinions.
        </p>
      </Section>

      <Section title="Retrieval">
        <Slider
          label="Sources"
          value={topK}
          min={3}
          max={12}
          step={1}
          onChange={onTopKChange}
          format={(v) => String(v)}
        />
        <Slider
          label="Community weight"
          value={communityWeight}
          min={0}
          max={1}
          step={0.05}
          onChange={onCommunityWeightChange}
          format={(v) => `${Math.round(v * 100)}%`}
          hint={`Share of sources from resident posts: ${Math.round(topK * communityWeight)} of ${topK}. Unused slots go to the other kind only if it has relevant matches; 0% means no community posts.`}
        />
      </Section>

      <Section title="Corpus">
        {loading && !status ? (
          <div className="space-y-2">
            <Skeleton className="h-1.5 w-full" />
            <Skeleton className="h-3 w-full" />
            <Skeleton className="h-3 w-full" />
            <Skeleton className="h-3 w-2/3" />
          </div>
        ) : status?.index.exists ? (
          <CorpusBreakdown status={status} />
        ) : (
          <p className="text-[12px] leading-snug text-subtle">
            No index yet. Run{" "}
            <code className="tabular text-[11px] text-muted">make ingest</code>.
          </p>
        )}
      </Section>

      {status?.llm && (
        <Section title="Models">
          <dl className="space-y-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-[12px] text-muted">Answers</dt>
              <dd className="tabular truncate text-[11px] text-subtle" title={status.llm}>
                {status.llm}
              </dd>
            </div>
            {status.embedder && (
              <div className="flex items-baseline justify-between gap-3">
                <dt className="text-[12px] text-muted">Retrieval</dt>
                <dd
                  className="tabular truncate text-[11px] text-subtle"
                  title={`${status.embedder.name} (${status.embedder.dimensions}d)`}
                >
                  {status.embedder.name.replace(/^ollama:/, "")}
                </dd>
              </div>
            )}
          </dl>
        </Section>
      )}

      <p className="mt-auto border-t border-line pt-4 text-[11px] leading-snug text-subtle">
        Summarizes public records. Not legal advice — confirm against the linked
        original before acting.
      </p>
    </aside>
  );
}
