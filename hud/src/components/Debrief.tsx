import { NAME } from "../brand";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { post } from "../api";
import { getPref } from "../prefs";
import { DEBRIEF_EVENT, DEBRIEF_SEEN_KEY, debriefScript, debriefSlides, nightKey, shouldAutoOpen,
  type DebriefItem, type DebriefWaiting } from "../debrief";
import type { Basil } from "../useBasil";
import FlagSwitch from "./FlagSwitch";
import Icon from "./Icon";
import Orb from "./Orb";
import { useData } from "./useData";

type Overnight = { items: DebriefItem[]; waiting?: DebriefWaiting[]; latest: string };
type Demo = { phrase: string; answer: string | null; reason?: string };

// answers already shown this session, so stepping back and forth doesn't run a demo twice
const demoCache = new Map<string, Demo>();

/** The feature, live: the item's logged "Try:" phrase runs through Basil's instant path (no model call) the
 *  moment its slide shows, and the real answer appears under it. */
function LiveDemo({ id, phrase }: { id: string; phrase: string }) {
  const [demo, setDemo] = useState<Demo | null>(demoCache.get(id) ?? null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (demoCache.has(id)) return;
    let live = true;
    post<Demo>(`/api/reveal/demo/${encodeURIComponent(id)}`)
      .then((d) => { demoCache.set(id, d); if (live) setDemo(d); })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [id]);
  if (failed) return null;
  return (
    <div className="mt-5 rounded-xl border border-glow/20 bg-white/[0.03] p-3.5 text-[14px]" aria-live="polite">
      <div className="deck-eyebrow mb-1.5 text-glow">Live demo</div>
      <p className="text-faint">You: “{phrase.replace(/^"|"$/g, "")}”</p>
      <p className="mt-1.5 leading-relaxed text-text">
        {!demo ? <span className="text-faint">{NAME} is answering…</span>
          : demo.answer ? <>{NAME}: {demo.answer}</>
          : <span className="text-dim">{demo.reason}</span>}
      </p>
    </div>
  );
}

/** The morning debrief. The first time the HUD opens between 5 AM and noon after a night of runs, Basil
 * walks through what they built: The user's stars first (the API orders them), each with a "Show me", then what
 * waits on him. Once per night per device; the overnight card's "Debrief" button brings it back. */
export default function Debrief({ basil, onTab }: { basil: Basil; onTab: (tab: string) => void }) {
  const { data } = useData<Overnight>("/api/overnight", basil.version, 10 * 60000);
  const items = useMemo(() => data?.items ?? [], [data]);
  const waiting = useMemo(() => data?.waiting ?? [], [data]);
  const slides = useMemo(() => debriefSlides(items, waiting), [items, waiting]);
  const [open, setOpen] = useState(false);
  const [i, setI] = useState(0);
  const touch = useRef<number | null>(null);
  const last = slides.length - 1;

  // on its own: once per night on this device, in the morning, when there's news
  useEffect(() => {
    if (!items.length || !getPref("debrief")) return;  // Basil → Settings → Morning debrief
    let seen = "";
    try { seen = localStorage.getItem(DEBRIEF_SEEN_KEY) ?? ""; } catch { /* private mode */ }
    const now = new Date();
    if (!shouldAutoOpen(true, seen, now)) return;
    try { localStorage.setItem(DEBRIEF_SEEN_KEY, nightKey(now)); } catch { /* private mode */ }
    setI(0);
    setOpen(true);
  }, [items.length]);

  // on request: the "Debrief" button on New since last night
  useEffect(() => {
    const show = () => { setI(0); setOpen(true); };
    window.addEventListener(DEBRIEF_EVENT, show);
    return () => window.removeEventListener(DEBRIEF_EVENT, show);
  }, []);

  const close = useCallback(() => setOpen(false), []);
  const go = useCallback((to: number) => setI(Math.max(0, Math.min(last, to))), [last]);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
      else if (e.key === "ArrowRight") setI((x) => Math.min(last, x + 1));
      else if (e.key === "ArrowLeft") setI((x) => Math.max(0, x - 1));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open, last, close]);

  if (!open || !slides.length) return null;
  const at = Math.min(i, last);
  const s = slides[at];
  // in Basil's own voice, on this device (the server plays it on the HUD that asked, softer at night)
  const readAloud = () => void post("/api/say", { text: debriefScript(items, waiting, new Date().getHours()) }).catch(() => undefined);
  const leave = (tab: string) => { close(); onTab(tab); };

  return (
    <div role="dialog" aria-modal="true" aria-label="Morning debrief"
      className="fixed inset-0 z-[65] flex flex-col bg-ink/95 px-5 pb-[max(20px,env(safe-area-inset-bottom))] pt-[max(14px,env(safe-area-inset-top))] backdrop-blur-md"
      onTouchStart={(e) => { touch.current = e.touches.length === 1 ? e.touches[0].clientX : null; }}
      onTouchEnd={(e) => {
        const from = touch.current;
        touch.current = null;
        if (from === null) return;
        const dx = (e.changedTouches[0]?.clientX ?? from) - from;
        if (Math.abs(dx) > 60) go(at + (dx < 0 ? 1 : -1));  // swipe left for the next one
      }}>
      <header className="relative mx-auto flex w-full max-w-lg items-center gap-3">
        <span className="deck-eyebrow flex items-center gap-1.5 text-glow"><Icon name="spark" size={12} /> Morning debrief</span>
        <button className="btn-ghost ml-auto" onClick={close} aria-label="Close the debrief" title="Close (Esc)">
          <Icon name="close" size={18} />
        </button>
      </header>

      <div key={at} className="relative mx-auto flex w-full max-w-lg flex-1 flex-col justify-center animate-rise motion-reduce:animate-none">
        <div className="mb-6 flex justify-center">
          <Orb state={basil.orb} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={s.kind === "intro" ? 112 : 64} />
        </div>
        {s.kind === "item" && (
          <div className="deck-eyebrow mb-2">{s.n} of {s.of}{s.partial ? " · in progress" : ""}</div>
        )}
        <h2 className="deck-display text-[30px] leading-tight sm:text-[38px]">{s.title}</h2>
        {s.body && <p className="mt-3 text-[16px] leading-relaxed text-dim">{s.body}</p>}
        {s.kind === "waiting" && (
          <ul className="mt-4 space-y-1.5 text-[15px]">
            {s.names.map((n) => <li key={n} className="flex gap-2"><span className="text-warn">•</span><span>{n}</span></li>)}
          </ul>
        )}
        {s.kind === "item" && s.demo && <LiveDemo key={s.id} id={s.id} phrase={s.demo} />}
        <div className="mt-6 flex flex-wrap gap-2">
          {s.kind === "intro" && (
            <button className="btn flex items-center gap-2" onClick={readAloud} disabled={basil.speaking}
              title={`${NAME} says the short version out loud`}>
              <Icon name="speaker" size={15} /> {basil.speaking ? "Speaking…" : "Read it to me"}
            </button>
          )}
          {s.kind === "item" && <button className="btn-primary" onClick={() => leave(s.tab)}>Show me</button>}
          {s.kind === "item" && s.id && <FlagSwitch id={s.id} version={basil.version} className="px-3 py-2 text-[13px]" />}
          {s.kind === "waiting" && <button className="btn" onClick={() => leave("Roadmap")}>See them in the roadmap</button>}
          {s.kind === "outro" && <button className="btn" onClick={() => leave("Roadmap")}>Open the roadmap</button>}
        </div>
      </div>

      <footer className="relative mx-auto flex w-full max-w-lg items-center gap-3">
        <button className="btn-ghost" disabled={at === 0} onClick={() => go(at - 1)} aria-label="Back">
          <Icon name="chevron" size={18} className="rotate-180" />
        </button>
        <div className="flex flex-1 justify-center gap-1.5" role="tablist" aria-label="Debrief progress">
          {slides.map((_, k) => (
            <button key={k} role="tab" aria-selected={k === at} aria-label={`Part ${k + 1} of ${slides.length}`} onClick={() => go(k)}
              className={`h-1.5 rounded-full transition-all ${k === at ? "w-5 bg-glow" : "w-1.5 bg-white/20 hover:bg-white/40"}`} />
          ))}
        </div>
        {at < last
          ? <button className="btn-primary flex items-center gap-1" onClick={() => go(at + 1)}>Next <Icon name="chevron" size={16} /></button>
          : <button className="btn-primary" onClick={close}>Done</button>}
      </footer>
    </div>
  );
}
