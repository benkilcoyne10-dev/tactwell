import { NAME } from "../brand";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import {
  WALK_KEY, applySync, merged, pace, paceLine, parseWalk, places, shellAssets, snapshot, syncLine, tap, toSend, totals,
  undo, unsentCount, type Snapshot, type Walk,
} from "../walk";

const load = (): Walk => { try { return parseWalk(localStorage.getItem(WALK_KEY)); } catch { return parseWalk(null); } };
const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
const timeout = () => (typeof AbortSignal.timeout === "function" ? AbortSignal.timeout(10_000) : undefined);

/** Keep a copy of this page on the phone (public/sw.js serves it when there's no signal). The start page is stored
 *  only after every file it needs, so the copy is never half there. */
async function keepForOffline() {
  if (!("caches" in window)) return;
  const entry = document.querySelector<HTMLScriptElement>('script[type="module"][src]');
  const res = await fetch("/", { cache: "no-store" });
  if (!res.ok || !entry) return;
  const loaded = performance.getEntriesByType("resource").map((r) => new URL(r.name, location.href))
    .filter((u) => u.origin === location.origin).map((u) => u.pathname);
  const assets = shellAssets(await res.clone().text(), new URL(entry.src).pathname, loaded);
  if (!assets) return;
  const cache = await caches.open("basil-walk");
  await cache.addAll(assets);
  await cache.put("/walk-shell", res);
  const keep = new Set([...assets, "/walk-shell"]);
  for (const k of await cache.keys()) if (!keep.has(new URL(k.url).pathname)) await cache.delete(k);
}

/** The doorstep page (/?walk): one thumb, readable in sunlight, counting with or without a signal. */
export default function WalkScreen() {
  const [walk, setWalk] = useState<Walk>(load);
  const ref = useRef(walk);
  const [failure, setFailure] = useState("");
  const [online, setOnline] = useState(() => navigator.onLine !== false);
  const [stored, setStored] = useState(true);
  const [, setTick] = useState(0);
  const busy = useRef(false);

  const change = useCallback((make: (w: Walk) => Walk) => {
    const next = make(ref.current);
    ref.current = next;
    try { localStorage.setItem(WALK_KEY, JSON.stringify(next)); setStored(true); } catch { setStored(false); }
    setWalk(next);
  }, []);

  /** One request at a time: send what's unsent, otherwise just read the tracker. */
  const sync = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const sent = toSend(ref.current);
      if (sent.length) {
        const res = await api<{ saved: string[]; rejected: { id: string; error: string }[]; kit: Snapshot }>(
          "/api/candidacy/walk", { method: "POST", json: { entries: sent }, signal: timeout() });
        change((w) => applySync(w, sent, res, new Date()));
      } else {
        const kit = await api<Snapshot>("/api/candidacy", { signal: timeout() });
        change((w) => ({ ...w, kit: snapshot(kit), where: w.where || places({ ...w, kit })[0] || "" }));
      }
      setFailure("");
    } catch (e) { setFailure((e as Error).message || "unreachable"); } finally { busy.current = false; }
  }, [change]);

  const dirty = toSend(walk).map((s) => `${s.id}:${s.rev}`).join();
  useEffect(() => { // a short pause after the last tap, then send; retry while anything waits
    if (!dirty) return;
    const soon = window.setTimeout(() => void sync(), 1500);
    const again = window.setInterval(() => void sync(), 15_000);
    return () => { window.clearTimeout(soon); window.clearInterval(again); };
  }, [dirty, sync]);

  useEffect(() => {
    document.title = "Signature walk";
    void sync();
    const keep = () => { void keepForOffline().catch(() => undefined); };
    const later = window.setTimeout(keep, 2000);
    let lock: { release: () => Promise<void> } | null = null;
    const wake = () => { // the screen stays on while the walk page is in front
      void (navigator as Navigator & { wakeLock?: { request: (t: string) => Promise<{ release: () => Promise<void> }> } })
        .wakeLock?.request("screen").then((l) => { lock = l; }).catch(() => undefined);
    };
    wake();
    const back = () => { setOnline(navigator.onLine !== false); if (!document.hidden) { wake(); setTick((n) => n + 1); void sync(); } };
    const beat = window.setInterval(() => { setTick((n) => n + 1); if (!document.hidden) void sync(); }, 60_000);
    window.addEventListener("online", back);
    window.addEventListener("offline", back);
    document.addEventListener("visibilitychange", back);
    return () => {
      window.clearTimeout(later); window.clearInterval(beat);
      window.removeEventListener("online", back); window.removeEventListener("offline", back);
      document.removeEventListener("visibilitychange", back);
      void lock?.release().catch(() => undefined);
    };
  }, [sync]);

  const now = new Date();
  const { total, today, here } = totals(walk, now);
  const p = pace(walk.kit, total, now);
  const shut = p.phase === "before" || p.phase === "closed";
  const ring = p.goal ? Math.min(1, total / p.goal) : 0;
  const refused = walk.sessions.filter((s) => s.error);
  const light = walk.light;
  const soft = light ? "border-black bg-white active:bg-black/10" : "border-white bg-black active:bg-white/15";
  const count = (n: number) => {
    change((w) => tap(w, n, new Date(), newId()));
    navigator.vibrate?.(n > 1 ? [15, 40, 15] : 20);
  };

  return (
    <main className={`fixed inset-0 z-50 flex select-none flex-col overflow-y-auto px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-[max(0.75rem,env(safe-area-inset-top))] ${light ? "bg-white text-black" : "bg-black text-white"}`}>
      <div className="mx-auto flex w-full max-w-md flex-1 flex-col">
        <header className="flex items-center justify-between gap-3">
          <a className="-ml-2 rounded-full px-3 py-2 text-[17px] font-semibold" href="/">‹ {NAME}</a>
          <button className={`rounded-full border-2 px-4 py-1.5 text-[15px] font-semibold ${soft}`}
            onClick={() => change((w) => ({ ...w, light: !w.light }))}>{light ? "Dark" : "Daylight"}</button>
        </header>

        <label className="mt-3 block text-[13px] font-bold uppercase tracking-wide">Where you are
          <input className={`mt-1 w-full select-text rounded-xl border-2 px-3 py-2.5 text-[18px] font-semibold normal-case tracking-normal ${soft}`}
            value={walk.where} maxLength={80} placeholder="Street or place"
            onChange={(e) => change((w) => ({ ...w, where: e.target.value }))} />
        </label>
        {places(walk).filter((x) => x !== walk.where).length > 0 && (
          <div className="mt-2 flex gap-2 overflow-x-auto">
            {places(walk).filter((x) => x !== walk.where).map((x) => (
              <button key={x} className={`shrink-0 rounded-full border-2 px-3 py-1 text-[14px] font-semibold ${soft}`}
                onClick={() => change((w) => ({ ...w, where: x }))}>{x}</button>
            ))}
          </div>
        )}

        <div className="flex flex-1 flex-col items-center justify-center py-3">
          <div className="text-[104px] font-black leading-none tabular-nums" aria-live="polite">{total}</div>
          <div className="mt-1 text-[20px] font-bold">{p.goal ? `of ${p.goal} signatures` : "signatures"}</div>

          <div className="relative mt-4 aspect-square w-[min(66vw,17rem,34vh)] min-w-44">
            <svg viewBox="0 0 100 100" className="absolute inset-0 -rotate-90" aria-hidden="true">
              <circle cx="50" cy="50" r="47" fill="none" stroke="currentColor" strokeOpacity="0.15" strokeWidth="5" />
              {ring > 0 && <circle cx="50" cy="50" r="47" fill="none" stroke="currentColor" strokeWidth="5" strokeLinecap="round"
                pathLength="100" strokeDasharray={`${ring * 100} 100`} />}
            </svg>
            <button className={`press absolute inset-[10%] flex touch-manipulation flex-col items-center justify-center rounded-full disabled:opacity-35 ${light ? "bg-black text-white" : "bg-white text-black"}`}
              disabled={shut} onClick={() => count(1)} aria-label="Add one signature">
              <span className="text-[64px] font-black leading-none">+1</span>
              <span className="mt-1 text-[15px] font-bold">{here ? `${here} here` : "tap per signature"}</span>
            </button>
          </div>

          <div className="mt-4 grid w-full grid-cols-2 gap-3">
            <button className={`rounded-full border-2 py-3.5 text-[18px] font-bold disabled:opacity-35 ${soft}`}
              disabled={!walk.undo.length} onClick={() => { change((w) => undo(w, new Date())); navigator.vibrate?.(40); }}>Undo</button>
            <button className={`rounded-full border-2 py-3.5 text-[18px] font-bold disabled:opacity-35 ${soft}`}
              disabled={shut} onClick={() => count(5)}>+5</button>
          </div>
        </div>

        <footer className="text-center">
          {p.phase === "before" && walk.kit && (
            <p className="text-[18px] font-black">Collecting opens {new Date(`${walk.kit.collect_from}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" })}.</p>
          )}
          <p className="text-[17px] font-bold leading-snug">{shut ? "" : `Today ${today} · `}{paceLine(p, walk.kit, total)}</p>
          <p className="mt-1.5 text-[14px] font-semibold" role="status">{syncLine(unsentCount(walk), online, failure)}</p>
          {refused.length > 0 && <p className="mt-1 text-[14px] font-bold">Not saved: {refused[0].error}. Tap Undo to take it back.</p>}
          {!stored && <p className="mt-1 text-[14px] font-bold">This browser won't keep counts: leave the page open until it says saved.</p>}
          {merged(walk).some((s) => s.walk) && <p className="mt-1 text-[13px]">Door-to-door counts are in your total: don't log those pages again.</p>}
        </footer>
      </div>
    </main>
  );
}
