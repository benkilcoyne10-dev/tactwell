import { NAME } from "../brand";
import { post } from "../api";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Mine = { name: string; steps: string[] };

/** The user's own protocols ("when I say 'game time', …"): run, or delete; saying it again with new steps edits it. */
export default function MyProtocols({ version }: { version: number }) {
  const { data, reload } = useData<{ protocols: Mine[] }>("/api/protocols/mine", version, 10 * 60000);
  const list = data?.protocols ?? [];
  const act = async (p: Mine, what: "run" | "remove") => {
    try {
      const out = await post<{ text?: string }>(`/api/protocols/mine/${encodeURIComponent(p.name.toLowerCase())}/${what}`);
      toast(what === "run" ? (out.text || `${p.name} ran`) : `Deleted "${p.name}"`, { icon: "spark", tone: "done" });
    } catch { toast(`Couldn't ${what === "run" ? "run" : "delete"} that`, { tone: "warn" }); }
    void reload();
  };
  return (
    <div className="deck-card mb-4 p-4">
      <div className="deck-eyebrow mb-2 flex items-center gap-1.5"><Icon name="spark" size={12} /> Your protocols</div>
      {list.length === 0 ? (
        <p className="text-[12.5px] leading-relaxed text-dim">
          Say "{NAME}, when I say 'game time', set the office lights bright and start a 90-minute focus block", then just
          say "game time". Lights, house modes, timers, focus blocks and your briefing; never unlocking or opening.
        </p>
      ) : (
        <ul className="space-y-2.5">
          {list.map((p) => (
            <li key={p.name} className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <p className="text-[14px] font-medium">"{p.name}"</p>
                <p className="text-[12px] text-dim">{p.steps.join(" · ")}</p>
              </div>
              <button className="chip shrink-0 py-1 text-[12px]" onClick={() => void act(p, "run")}>Run</button>
              <button className="shrink-0 pt-1 text-[11px] text-faint hover:text-bad" onClick={() => window.confirm(`Delete the protocol "${p.name}"?\n\n${p.steps.join("\n")}`) && void act(p, "remove")}>Delete</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
