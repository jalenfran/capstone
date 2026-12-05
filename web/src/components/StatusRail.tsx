import { SidePanel, SidePanelClose } from "@/components/ui/SidePanel";
import { Slider } from "@/components/ui/Slider";

interface StatusRailProps {
  open: boolean;
  onClose: () => void;
  topK: number;
  onTopKChange: (k: number) => void;
  communityWeight: number;
  onCommunityWeightChange: (w: number) => void;
  disabled: boolean;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="label-section text-subtle">{title}</h2>
      {children}
    </section>
  );
}

/**
 * What the community-weight slider will actually do, in words.
 *
 * The slider replaced a separate All / Official / Community switch: 0% is
 * official records only and 100% is resident posts only (the API gives a tier
 * with a zero share no slots at all), so the two ends say so outright.
 */
function weightHint(topK: number, weight: number): string {
  if (weight <= 0) return "Official records only. No resident posts will be cited.";
  if (weight >= 1) return "Resident posts only. No official records will be cited.";
  return (
    `Share of sources from resident posts: ${Math.round(topK * weight)} of ${topK}. ` +
    "Unused slots go to the other kind only if it has relevant matches."
  );
}

export function StatusRail({
  open,
  onClose,
  topK,
  onTopKChange,
  communityWeight,
  onCommunityWeightChange,
  disabled,
}: StatusRailProps) {
  return (
    <SidePanel
      side="left"
      inlineAt="lg"
      open={open}
      onClose={onClose}
      label="Filters"
      className="w-[264px] bg-surface"
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-line px-5 lg:hidden">
        <h2 className="text-sm font-semibold text-text">Filters</h2>
        <SidePanelClose inlineAt="lg" onClose={onClose} />
      </div>

      <div className="flex flex-1 flex-col gap-6 overflow-y-auto px-5 py-6">
        <Section title="Retrieval">
          <Slider
            label="Sources"
            value={topK}
            min={3}
            max={12}
            step={1}
            onChange={onTopKChange}
            format={(v) => String(v)}
            disabled={disabled}
          />
          <Slider
            label="Community weight"
            value={communityWeight}
            min={0}
            max={1}
            step={0.05}
            onChange={onCommunityWeightChange}
            format={(v) => `${Math.round(v * 100)}%`}
            // The track is the split itself: coral for the community share,
            // a quieter blue for the official remainder.
            fill="var(--color-community)"
            rest="color-mix(in oklch, var(--color-accent) 40%, var(--color-line))"
            hint={weightHint(topK, communityWeight)}
            disabled={disabled}
          />
          <p className="text-[13px] leading-relaxed text-muted">
            <span className="font-medium text-accent">Official records</span> are the
            city&rsquo;s binding decisions.{" "}
            <span className="font-medium text-community">Community posts</span> are
            residents&rsquo; opinions.
          </p>
        </Section>

        <p className="mt-auto border-t border-line pt-4 text-[13px] leading-relaxed text-muted">
          Summarizes public records. Not legal advice — confirm against the linked
          original before acting.
        </p>
      </div>
    </SidePanel>
  );
}
