import { NAME } from "../brand";
import type { Basil } from "../useBasil";
import { LeafMark } from "./Orb";
import { useData } from "./useData";

// Today's one mood line lives on its own so Today doesn't pull the whole Us page (17 KB) into the entry bundle the
// phone waits for. Us.tsx (lazy, under Basil → Us) shares these types.

export type MoodNow = { feeling: string; why: string; intensity: number; color: string; also: { feeling: string; why: string }[] };
export type BondOut = {
  mood: MoodNow;
  last_days: Record<string, { feeling: string; why: string; intensity: number }>;
  us: {
    met: string; days_together: number; conversations: number; moments: { date: string; text: string; source: string }[];
    next_anniversary?: { id: string; label: string; date: string; days: number } | null;
  };
};

/** One line for Today: how Basil's feeling and why. */
export function MoodLine({ basil, onOpen }: { basil: Basil; onOpen: () => void }) {
  const { data } = useData<BondOut>("/api/bond", basil.version, 10 * 60000);
  const m = data?.mood;
  if (!m) return null;
  return (
    <button onClick={onOpen} className="mt-1.5 flex max-w-full items-center gap-2 text-left text-[13px] text-dim hover:text-text" title={`How ${NAME}'s doing`}>
      <LeafMark size={13} />
      <span className="truncate">{NAME}'s feeling <span style={{ color: m.color }}>{m.feeling}</span> · {m.why}</span>
    </button>
  );
}
