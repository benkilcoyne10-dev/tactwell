import { NAME } from "../brand";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Level = "ask" | "tell" | "do";
type Row = { key: string; name: string; level: Level; means: string; set_by_owner?: boolean };
type Ladder = { levels: Row[]; fixed: Row[]; done_on_my_own: { at: string; category: string; text: string }[] };
type Review = { line: string; categories: { key: string; name: string; count: number; examples: string[]; tighten?: object }[] };

const LABEL: Record<Level, string> = { ask: "Ask", tell: "Do + tell", do: "Just do" };

/** Autonomy ladder: per category, how far Basil goes on his own. The lock, door, money and send gates are shown
 *  fixed: they always wait for the user's yes and can't be moved here. */
export default function AutonomyLadder({ version }: { version: number }) {
  const { data, reload } = useData<Ladder>("/api/autonomy/ladder", version, 10 * 60000);
  const week = useData<Review>("/api/autonomy/review", version, 10 * 60000);
  if (!data) return null;
  const set = async (row: Pick<Row, "key" | "name" | "level">, level: Level) => {
    if (row.level === level) return;
    try {
      await post("/api/autonomy/ladder", { category: row.key, level });
      toast(`${row.name.split(" (")[0]}: ${LABEL[level].toLowerCase()}`, { tone: "done" });
      await Promise.all([reload(), week.reload()]);
    } catch (e) { toast((e as Error).message || "Couldn't change that", { tone: "warn" }); }
  };
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow">Autonomy ladder</div>
      <ul className="mt-2 space-y-1.5">
        {data.levels.map((row) => (
          <li key={row.key} className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 text-[13px]">{row.name.split(" (")[0]}</span>
            <span className="flex gap-1" role="group" aria-label={`${row.name}: how far ${NAME} goes`}>
              {(["ask", "tell", "do"] as Level[]).map((lv) => (
                <button key={lv} onClick={() => void set(row, lv)} aria-pressed={row.level === lv}
                  className={`chip text-[11.5px] ${row.level === lv ? "chip-glow" : "hover:text-text"}`}>{LABEL[lv]}</button>
              ))}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[11.5px] text-faint">
        Always waits for your yes: {data.fixed.map((f) => f.name).join(", ")}.
      </p>
      {week.data && (
        <div className="mt-3 border-t border-white/[0.05] pt-2">
          <div className="text-[12.5px] text-dim">{week.data.line}</div>
          <ul className="mt-1.5 space-y-1.5">
            {week.data.categories.map((g) => (
              <li key={g.key} className="flex items-center gap-2 text-[12px]">
                <span className="min-w-0 flex-1 truncate" title={g.examples.join("\n")}>
                  <span className="font-mono text-glow">{g.count}</span> {g.name.split(" (")[0]} · <span className="text-faint">{g.examples[0]}</span>
                </span>
                {g.tighten && <button className="chip text-[11.5px] hover:text-text" onClick={() => void set({ ...g, level: "do" }, "ask")}>Ask me first</button>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
