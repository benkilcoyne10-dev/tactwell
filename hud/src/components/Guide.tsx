import { useEffect, useRef, useState, type RefObject } from "react";
import { NAME } from "../brand";
import { canTip, closed, KEY, load, showed, TIP_MS, TIPS, TOUR, TOUR_KEY, type GuideState, type Mode } from "../guideRules";
import Avatar from "./Avatar";

// The assistant's chosen avatar on a small perch by the chat box: the tour after the first run, and a rare tip.
// A chunk of its own (Console loads it lazily); CSS motion only, no sounds, no AI calls.
const get = () => { try { return load(localStorage.getItem(KEY)); } catch { return load(null); } };
const put = (s: GuideState) => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* no storage: this tab only */ } dispatchEvent(new Event(KEY)); };
const go = (tab: string) => dispatchEvent(new CustomEvent("basil:navigate", { detail: tab }));

const CSS = `.tg-p{position:relative;width:40px;height:40px;display:grid;place-items:center;transition:transform .3s}
.tg-p:after{content:"";position:absolute;bottom:-3px;left:5px;right:5px;height:8px;border-radius:99px;background:#ffffff17;z-index:-1}
.tg-t{transform:rotate(-7deg)}.tg-c{animation:tg-b 3s ease-in-out infinite}.tg-hop{animation:tg-h .45s ease-out 2}.tg-hop1{animation:tg-h .45s ease-out}
.tg-wave{animation:tg-w .35s ease-in-out 4;transform-origin:50% 90%}
@keyframes tg-b{50%{transform:translateY(-2px)}}@keyframes tg-h{40%{transform:translateY(-9px)}}
@keyframes tg-w{25%{transform:rotate(-12deg)}75%{transform:rotate(12deg)}}
@media(prefers-reduced-motion:reduce){.tg-p,.tg-c{animation:none!important;transition:none;transform:none!important}}`;

/** `hold`: "What should I call you?" is still open (or not known yet). The tour starts when that is answered. */
export default function Guide({ input, listening, hold }: { input: RefObject<HTMLInputElement | null>; listening: boolean; hold: boolean }) {
  const [s, setS] = useState(get);
  const [step, setStep] = useState(-1); // tour step; -1: no tour
  const [tip, setTip] = useState(-1);
  const [act, setAct] = useState(""); // "hop" when it has something to say, "wave" goodbye
  const [think, setThink] = useState(false); // browser demo only: tilts while a chat answer is coming
  const opened = useRef(Date.now()), typed = useRef(0), mic = useRef(listening);
  mic.current = listening;

  useEffect(() => {
    const sync = () => setS(get());
    const tour = () => {
      if (hold) return;
      if (document.documentElement.dataset.setupCard === "open") return; // Today's setup card is still open: its Done starts the tour
      try { if (localStorage.getItem(TOUR_KEY) !== "go") return; localStorage.removeItem(TOUR_KEY); } catch { return; }
      setStep(0); setAct("hop"); go(TOUR[0].tab);
    };
    const key = () => { typed.current = Date.now(); };
    // Only the browser demo sends this: "think" while an answer is coming, "done" when it arrives.
    const react = (e: Event) => { const d = (e as CustomEvent).detail; setThink(d === "think"); if (d === "done") setAct("hop1"); };
    tour();
    addEventListener(KEY, sync); addEventListener("tactwell:tour", tour); addEventListener("keydown", key); addEventListener("tactwell:guide", react);
    return () => { removeEventListener(KEY, sync); removeEventListener("tactwell:tour", tour); removeEventListener("keydown", key); removeEventListener("tactwell:guide", react); };
  }, [hold]);

  useEffect(() => {
    if (tip >= 0 || step >= 0) return;
    const id = setInterval(() => {
      const now = Date.now(), el = input.current, cur = get();
      const busy = mic.current || !!el?.value || document.activeElement === el;
      if (!canTip(cur, { now, opened: opened.current, typed: typed.current, busy, touring: false })) return;
      put(showed(cur, now));
      setTip(Math.floor(now / 86_400_000) % TIPS.length); setAct("hop");
    }, 15_000);
    return () => clearInterval(id);
  }, [tip, step, input]);

  const bye = () => setAct("wave");
  const endTip = (byX: boolean) => { put(closed(get(), Date.now(), byX)); setTip(-1); bye(); };
  const endTour = () => { setStep(-1); bye(); };
  const never = () => { put({ ...get(), mode: "tips" }); setTip(-1); setStep(-1); bye(); };
  const move = (d: number) => { const n = step + d; if (n >= TOUR.length) return endTour(); setStep(n); go(TOUR[n].tab); };
  const x = () => (step >= 0 ? endTour() : endTip(true));
  const open = step >= 0 || tip >= 0;

  useEffect(() => { if (tip < 0) return; const t = setTimeout(() => endTip(false), TIP_MS); return () => clearTimeout(t); }, [tip]);
  useEffect(() => { if (!act) return; const t = setTimeout(() => setAct(""), 1400); return () => clearTimeout(t); }, [act]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") x(); };
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  });

  if (s.mode === "off") return null;
  return (
    <div className="absolute -top-12 right-4 z-10">
      <style>{CSS}</style>
      {open && (
        <div role={step >= 0 ? "dialog" : "status"} aria-label={step >= 0 ? `Tour, step ${step + 1} of ${TOUR.length}` : "Tip"}
          className="panel absolute bottom-12 right-0 w-64 p-3 text-[13px] text-text">
          <button type="button" className="absolute right-2 top-1.5 text-faint hover:text-text" aria-label="Close" onClick={x}>✕</button>
          <p className="pr-5">{(step >= 0 ? TOUR[step].say : TIPS[tip]).replaceAll("{name}", NAME)}</p>
          {step >= 0 && (
            <div className="mt-2 flex items-center gap-2">
              <span className="text-[11px] text-faint">{step + 1} of {TOUR.length}</span>
              <button type="button" className="btn ml-auto px-2 py-1 text-xs" disabled={!step} onClick={() => move(-1)}>Back</button>
              <button type="button" className="btn-primary px-2 py-1 text-xs" onClick={() => move(1)}>{step === TOUR.length - 1 ? "Done" : "Next"}</button>
            </div>
          )}
          <div className="mt-2 flex gap-3 text-[11px] text-faint">
            {step >= 0 && <button type="button" className="underline" onClick={endTour}>Skip tour</button>}
            <button type="button" className="underline" onClick={never}>Don't show again</button>
          </div>
        </div>
      )}
      <div className={`tg-p${open || think ? " tg-t" : ""}`}><div className={`tg-c${act ? ` tg-${act}` : ""}`}><Avatar size={28} /></div></div>
    </div>
  );
}

/** Settings: On, Tips off (the character stays), Off. */
export function GuideSwitch() {
  const [m, setM] = useState<Mode>(() => get().mode);
  const pick = (mode: Mode) => { put({ ...get(), mode }); setM(mode); };
  return (
    <div role="radiogroup" aria-label="Guide" className="flex gap-1.5 py-3">
      {([["on", "On"], ["tips", "Tips off"], ["off", "Off"]] as const).map(([k, l]) => (
        <button key={k} type="button" role="radio" aria-checked={m === k} onClick={() => pick(k)}
          className={`btn px-3 py-1.5 text-xs${m === k ? " ring-2 ring-glow" : ""}`}>{l}</button>
      ))}
    </div>
  );
}
