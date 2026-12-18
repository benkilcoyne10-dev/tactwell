import { useState } from "react";
import { post } from "../api";
import { NAME } from "../brand";
import Icon from "./Icon";
import { useData } from "./useData";

type Status = { running: number | null; song: string; color: string; text?: string };

/** Light show 1 (gentle, ~75 s) and 2 (a Christmas song, one named colour every 16 beats). Also by voice:
 * "light show 2", "stop light show". From here never in quiet hours (9 PM to 7:30 AM). */
export default function LightShows() {
  const [version, setVersion] = useState(0);
  const status = useData<Status>("/api/lightshow", version, 5000);
  const [song, setSong] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState("");
  const running = status.data?.running ?? null;

  const run = async (which: "1" | "2" | "stop") => {
    setBusy(which);
    try {
      const r = await post<Status>(`/api/lightshow/${which}`, which === "2" && song.trim() ? { song: song.trim() } : {});
      setSaid(r.text ?? "");
      setVersion((v) => v + 1);
    } finally { setBusy(""); }
  };

  return (
    <div className="panel">
      <div className="mb-3 flex items-center gap-2">
        <span className="label">Light shows</span>
        <span className="text-xs text-faint">or say “{NAME}, light show 2”</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button disabled={!!busy || !!running} onClick={() => void run("1")}
          className="flex items-center gap-2 rounded-xl border border-edge bg-raised px-3 py-2 text-sm hover:border-glow/40 disabled:opacity-50">
          <Icon name="bulb" size={14} /> Light show 1
        </button>
        <input value={song} onChange={(e) => setSong(e.target.value)} placeholder="Rockin' Around the Christmas Tree"
          aria-label="Song for light show 2" disabled={!!running}
          className="min-w-0 flex-1 rounded-xl border border-edge bg-ink px-3 py-2 text-sm" />
        <button disabled={!!busy || !!running} onClick={() => void run("2")}
          className="flex items-center gap-2 rounded-xl border border-edge bg-raised px-3 py-2 text-sm hover:border-glow/40 disabled:opacity-50">
          <Icon name="bulb" size={14} /> Light show 2
        </button>
        <button disabled={!!busy} onClick={() => void run("stop")}
          className="rounded-xl border border-edge bg-raised px-3 py-2 text-sm hover:border-glow/40 disabled:opacity-50">
          Stop
        </button>
      </div>
      {running ? (
        <p className="mt-3 text-xs text-glow">
          Light show {running} is on{status.data?.song ? `: ${status.data.song}` : ""}
          {status.data?.color ? ` (${status.data.color})` : ""}
        </p>
      ) : said ? <p className="mt-3 text-xs text-glow animate-rise">{said}</p> : null}
    </div>
  );
}
