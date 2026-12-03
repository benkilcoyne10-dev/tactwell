import { md } from "../clock";
import { post } from "../api";
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Watch = { id: string; term: string; since: number; until: number };

/** "Tell me when the Frontier email comes in": what Basil is watching the inbox for, each until it arrives. */
export default function WatchList({ version }: { version: number }) {
  const { data, reload } = useData<{ watches: Watch[] }>("/api/watches", version, 10 * 60000);
  const watches = data?.watches ?? [];
  if (!watches.length) return null;
  const stop = async (w: Watch) => {
    try { await post(`/api/watches/${w.id}/remove`); toast(`Stopped watching for ${w.term}`, { tone: "done" }); }
    catch { toast("Couldn't stop that watch", { tone: "warn" }); }
    void reload();
  };
  return (
    <Card className="mb-4 p-4">
      <TileHead icon="send" hue="sky" title="Watching the inbox for">
        <span className="text-[11px] text-faint">{watches.length}</span>
      </TileHead>
      <ul className="mt-3 space-y-1.5 text-[13px]">
        {watches.map((w) => (
          <li key={w.id} className="flex items-center gap-2">
            <span className="min-w-0 flex-1 truncate">An email from or about <span className="text-text">{w.term}</span></span>
            <span className="shrink-0 text-[11px] text-faint">
              until {md(w.until * 1000)}
            </span>
            <button className="shrink-0 text-[11px] text-faint hover:text-text" onClick={() => void stop(w)}>Stop</button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
