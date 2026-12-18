import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import Icon from "./Icon";
import { TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

const STEP = "grid h-6 w-6 shrink-0 place-items-center rounded-full bg-white/[0.07] text-[12px] font-semibold";
type Now = { title: string; artist: string; album: string; art: string; playing: boolean; device: string; volume: number | null };
type Dev = { id: string; name: string; type: string; active: boolean };
type Sp = {
  configured: boolean; connected: boolean; account: { name?: string; product?: string }; now: Now | null; devices: Dev[];
  error: string; redirects: string[]; off?: boolean;
};

const DEV_ICON: Record<string, string> = { Smartphone: "phone", Computer: "expand", Tablet: "phone", Speaker: "speaker", CastAudio: "speaker" };

/** The user's Spotify (HUD 2.0 tile): the one-time setup, then a mini player: the album art, what's playing and where,
 *  back / play-pause / next, and the devices to move the music to (a phone can also play through a speaker). */
export default function SpotifyCard({ version }: { version: number }) {
  const { data, reload } = useData<Sp>("/api/spotify", version, 15000);
  const [cid, setCid] = useState("");
  const [busy, setBusy] = useState(false);
  if (!data || data.off) return null; // off: BASIL_MUSIC_SERVICE=none
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); } catch (e) { toast((e as Error).message || `Couldn't reach ${NAME}`, { tone: "warn" }); }
    finally { setBusy(false); await reload(); }
  };
  const act = (body: Record<string, unknown>) => run(async () => {
    const r = await post<{ ok: boolean; said: string }>("/api/spotify/control", body);
    if (!r.ok) toast(r.said, { tone: "warn" });
  });
  const copy = async (text: string) => {
    try { await navigator.clipboard.writeText(text); toast("Copied", { tone: "done" }); } catch { toast(text); }
  };

  if (!data.connected) {
    return (
      <section className="panel" aria-label="Spotify">
        <TileHead icon="music" hue="violet" title="Spotify">
          <span className="chip py-0.5 text-[12px]">Not connected</span>
        </TileHead>
        {data.error && <p className="mt-2 text-[12.5px] text-warn">{data.error}</p>}
        <p className="mt-2 text-[13.5px] text-dim">Music by voice, on your phone or this PC.</p>
        <details className="mt-2" open={data.configured || undefined}>
        <summary className="btn-ghost inline-block cursor-pointer list-none text-[12.5px]">Set it up, 2 minutes</summary>
        <ol className="mt-3 flex flex-col gap-2.5 text-[13.5px]">
          <li className="flex gap-3">
            <span className={STEP}>1</span>
            <span className="min-w-0">
              On <a className="text-glow underline-offset-2 hover:underline" href="https://developer.spotify.com/dashboard" target="_blank" rel="noreferrer">developer.spotify.com/dashboard</a>,
              create an app named {NAME}, tick <span className="font-medium">Web API</span>, and add these redirect URIs:
              <span className="mt-1.5 flex flex-col gap-1">
                {(data.redirects ?? []).map((u) => (
                  <button key={u} className="chip max-w-full justify-start truncate py-1 text-left text-[12px]" onClick={() => void copy(u)} title="Copy">
                    <span className="truncate">{u}</span>
                  </button>
                ))}
              </span>
            </span>
          </li>
          <li className="flex gap-3">
            <span className={STEP}>2</span>
            <span className="min-w-0 flex-1">
              Paste the app's Client ID:
              <form className="mt-1.5 flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { await post("/api/spotify/setup", { client_id: cid }); setCid(""); }); }}>
                <input className="input min-w-0 flex-1 py-2 font-mono text-[12.5px]" aria-label="Spotify Client ID" placeholder={data.configured ? "Saved. Paste a new one to replace it" : "32 letters and numbers"}
                  value={cid} onChange={(e) => setCid(e.target.value.trim())} />
                <button className="btn" type="submit" disabled={busy || cid.length !== 32}>Save</button>
              </form>
            </span>
          </li>
          <li className="flex gap-3">
            <span className={STEP}>3</span>
            <span className="min-w-0 flex-1">
              <button className="btn-primary py-2" disabled={busy || !data.configured}
                onClick={() => void run(async () => { const r = await post<{ url: string }>("/api/spotify/login", {}); window.location.assign(r.url); })}>
                Connect Spotify
              </button>
              <span className="mt-1 block text-[12px] text-faint">You approve on Spotify's own page; {NAME} never sees your password.</span>
            </span>
          </li>
        </ol>
        </details>
      </section>
    );
  }

  const n = data.now;
  return (
    <section className="panel" aria-label="Spotify">
      <TileHead icon="music" hue="violet" title="Spotify">
        <span className={`chip py-0.5 text-[12px] ${n?.playing ? "chip-glow" : ""}`}>{n?.playing ? "Playing" : n ? "Paused" : "Idle"}</span>
      </TileHead>
      {data.error && <p className="mt-2 text-[12.5px] text-warn">{data.error}</p>}
      <div className="mt-3.5 flex items-center gap-3.5">
        {n?.art ? <img src={n.art} alt="" className="h-16 w-16 shrink-0 rounded-xl object-cover" />
          : <span className="icon-tile hue-violet h-16 w-16 rounded-xl"><Icon name="music" size={24} /></span>}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[16px] font-semibold">{n ? n.title : "Nothing playing"}</span>
          {n && <span className="block truncate text-[13px] text-dim">{n.artist}</span>}
          {n?.device && <span className="mt-0.5 block truncate text-[12px] text-faint">on {n.device}</span>}
        </span>
      </div>
      <div className="mt-3.5 flex items-center justify-center gap-3">
        <button className="grid h-11 w-11 place-items-center rounded-full bg-white/[0.06] text-dim transition-transform duration-150 hover:text-text active:scale-[0.97]"
          disabled={busy} aria-label="Previous song" onClick={() => void act({ action: "previous" })}>
          <Icon name="chevron" size={18} className="rotate-180" />
        </button>
        <button className="grid h-14 w-14 place-items-center rounded-full bg-glow text-on-accent transition-transform duration-150 active:scale-[0.97]"
          disabled={busy} aria-label={n?.playing ? "Pause" : "Play"} onClick={() => void act({ action: n?.playing ? "pause" : "resume" })}>
          <Icon name={n?.playing ? "pause" : "play"} size={22} />
        </button>
        <button className="grid h-11 w-11 place-items-center rounded-full bg-white/[0.06] text-dim transition-transform duration-150 hover:text-text active:scale-[0.97]"
          disabled={busy} aria-label="Next song" onClick={() => void act({ action: "next" })}>
          <Icon name="chevron" size={18} />
        </button>
      </div>
      {data.devices.length > 0 && (
        <div className="mt-4">
          <div className="text-[12px] font-semibold text-faint">Play on</div>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {data.devices.map((d) => (
              <button key={d.id} aria-pressed={d.active} className={`chip py-1 ${d.active ? "chip-glow" : "hover:text-text"}`} disabled={busy || d.active}
                onClick={() => void act({ action: "transfer", device: d.name })}>
                <Icon name={DEV_ICON[d.type] ?? "speaker"} size={13} /> {d.name}
              </button>
            ))}
          </div>
        </div>
      )}
      <details className="mt-3">
        <summary className="btn-ghost inline-block cursor-pointer list-none text-[12px]">More</summary>
        <div className="mt-2 flex flex-col items-start gap-2 text-[12px] leading-snug text-faint">
          <span>Say "{NAME}, play my focus playlist" or "next song".</span>
          <span>Your phone is listed while Spotify is open on it.</span>
          {data.account?.name && <span>Signed in as {data.account.name}{data.account.product === "premium" ? " · Premium" : ""}</span>}
          <button className="btn-ghost text-[12px]" disabled={busy}
            onClick={() => { if (window.confirm(`Disconnect Spotify from ${NAME}?`)) void run(() => post("/api/spotify/disconnect", {})); }}>
            Disconnect
          </button>
        </div>
      </details>
    </section>
  );
}
