import { post } from "../api";
import Icon from "./Icon";
import { useData } from "./useData";

type Feature = { show: boolean; key?: string; say?: string; hint?: string };

/** This morning's one thing to try (Lovi's "start a chat" card): tap it and the words land in the chat box, ready to
 *  send or change. */
export default function FeatureChip({ version }: { version: number }) {
  const { data, reload } = useData<Feature>("/api/feature-of-the-day", version, 30 * 60000);
  if (!data?.show || !data.say) return null;
  const done = async () => {
    try { await post("/api/feature-of-the-day/dismiss"); } catch { /* it lapses at noon anyway */ }
    void reload();
  };
  return (
    <div className="deck-card flex min-h-[68px] items-center gap-3 p-3">
      <span className="icon-tile hue-violet"><Icon name="mic" size={16} /></span>
      <button className="press min-h-12 min-w-0 flex-1 text-left" title={data.hint}
        onClick={() => { window.dispatchEvent(new CustomEvent("basil:prefill", { detail: data.say })); void done(); }}>
        <span className="block text-[12px] font-medium text-faint">Try saying</span>
        <span className="block truncate text-[14.5px] font-medium">“{data.say}”</span>
      </button>
      <button className="btn-ghost shrink-0 p-2" onClick={() => void done()} aria-label="Not now" title="Not now">
        <Icon name="close" size={14} />
      </button>
    </div>
  );
}
