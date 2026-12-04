import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import { progressPct, showsNow } from "../lib";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Now = {
  title: string; artist: string; art: string; playing: boolean; progress_ms: number; duration_ms: number; where: string;
};
type NowResp = { connected: boolean; now: Now | null };

/** Now playing (HUD 2.0, from the Appllama mini-player study in hud/research/nowplaying): the art, the title over
 *  "artist · on the main speaker", play/pause and next, a hairline of progress. On Today while music plays; on the wall
 *  as a quiet read-only line (a tap there closes the wall, so no buttons). */
export default function NowPlaying({ version, wall = false }: { version: number; wall?: boolean }) {
  const { data, reload } = useData<NowResp>("/api/spotify/now", version, 15000);
  const [busy, setBusy] = useState(false);
  const [, setTick] = useState(0);
  const lastPlaying = useRef(0);
  const readAt = useRef(Date.now());
  const n = data?.now ?? null;
  useEffect(() => { readAt.current = Date.now(); }, [data]);
  if (n?.playing) lastPlaying.current = Date.now();
  useEffect(() => {
    if (!n?.playing) return;
    const id = window.setInterval(() => setTick((x) => x + 1), 1000); // the hairline moves between reads
    return () => window.clearInterval(id);
  }, [n?.playing]);
  if (!data?.connected || !showsNow(n, lastPlaying.current, Date.now()) || !n) return null;
  const pct = progressPct(n, Date.now() - readAt.current);
  const sub = [n.artist, n.where ? `on ${n.where}` : "", n.playing ? "" : "paused"].filter(Boolean).join(" · ");

  if (wall) {
    return (
      <div className="flex min-w-0 items-center gap-4" aria-label="Now playing">
        {n.art ? <img src={n.art} alt="" className="h-16 w-16 shrink-0 rounded-xl object-cover" />
          : <span className="icon-tile hue-violet h-16 w-16 rounded-xl"><Icon name="music" size={24} /></span>}
        <span className="min-w-0">
          <span className="block truncate text-[22px] font-semibold">{n.title}</span>
          <span className="block truncate text-[15px] text-dim">{sub}</span>
        </span>
      </div>
    );
  }

  const act = async (action: string) => {
    setBusy(true);
    try {
      const r = await post<{ ok: boolean; said: string }>("/api/spotify/control", { action });
      if (!r.ok) toast(r.said, { tone: "warn" });
    } catch (e) {
      toast((e as Error).message || `Couldn't reach ${NAME}`, { tone: "warn" });
    } finally {
      setBusy(false);
      await reload();
    }
  };
  return (
    <section className="panel relative overflow-hidden" aria-label="Now playing">
      <div className="flex items-center gap-3">
        {n.art ? <img src={n.art} alt="" className="h-12 w-12 shrink-0 rounded-lg object-cover" />
          : <span className="icon-tile hue-violet h-12 w-12 rounded-lg"><Icon name="music" size={20} /></span>}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[15px] font-semibold">{n.title}</span>
          <span className="block truncate text-[12.5px] text-dim">{sub}</span>
        </span>
        <button className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-glow text-on-accent transition-transform duration-150 active:scale-[0.97]"
          disabled={busy} aria-label={n.playing ? "Pause" : "Play"} onClick={() => void act(n.playing ? "pause" : "resume")}>
          <Icon name={n.playing ? "pause" : "play"} size={18} />
        </button>
        <button className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-white/[0.06] text-dim transition-transform duration-150 hover:text-text active:scale-[0.97]"
          disabled={busy} aria-label="Next song" onClick={() => void act("next")}>
          <Icon name="chevron" size={18} />
        </button>
      </div>
      <span className="absolute inset-x-0 bottom-0 h-[2px] bg-white/[0.06]" aria-hidden>
        <span className="block h-full bg-glow transition-[width] duration-1000 ease-linear" style={{ width: `${pct}%` }} />
      </span>
    </section>
  );
}
