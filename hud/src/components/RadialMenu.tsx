import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { LONG_PRESS_MS, radialSpots } from "../lib";
import { litRooms, protocolSaid, type Said } from "../truth";
import Icon from "./Icon";
import { useData } from "./useData";
import FocusRing from "./FocusRing";
import { toast } from "./Toasts";
import { openBrainDump } from "../braindump";

type QuickAction = { key: string; icon: string; label: string; run: (basil: Basil) => Promise<string | Said> };
export type FocusState = { active: boolean; text?: string; label?: string; start?: string; until?: string; minutes_left?: number;
  summary?: string | null; held?: number; pick_up?: string };
const FOCUS_MIN = 45;

/** While a focus block runs, the Focus spot ends it instead and says what was held. */
const END_FOCUS: QuickAction = { key: "focus", icon: "focus", label: "End focus", run: async () => {
  const out = await post<FocusState>("/api/focus/stop");
  return out.summary || "Focus over: nothing was held";
} };

/** The quick actions. Each is safe to do in one tap: lights off, and lock up (locks and closes only, never unlocks
 * or opens, which stay behind the confirmation gate). */
const ACTIONS: QuickAction[] = [
  { key: "lights", icon: "bulb", label: "Lights off", run: async (basil) => {
    const { rooms: lit, unread } = litRooms(basil.state?.house);
    if (unread) return { text: `${NAME} can't read the lights: the house isn't connected`, warn: true };
    await Promise.all(lit.map((room) => post("/api/device", { kind: "light", room, on: false })));
    return lit.length ? `${lit.length} light${lit.length === 1 ? "" : "s"} off` : "Lights were already off";
  } },
  { key: "lockup", icon: "lock", label: "Lock up", run: async () => {
    return protocolSaid(await post<{ text?: string; failed?: string[] }>("/api/protocols/lockdown"));
  } },
  { key: "focus", icon: "focus", label: "Focus", run: async () => {
    const f = await post<FocusState>("/api/focus", { minutes: FOCUS_MIN });
    return `Focus for ${f.minutes_left ?? FOCUS_MIN} min: non-urgent notices wait until it ends`;
  } },
  { key: "dump", icon: "memory", label: "Brain dump", run: async () => { openBrainDump(); return ""; } },
  { key: "timer", icon: "activity", label: "Timer", run: async () => prefill("Set a timer for ") },
];

/** Start a chat message for the user to finish (the chat opens and focuses); nothing is sent. */
function prefill(text: string): string {
  window.dispatchEvent(new CustomEvent("basil:prefill", { detail: text }));
  return "";
}

/** One quiet chip while a focus block runs ("Focus · 32 min left"), with a tap to end it early. */
export function FocusChip({ basil }: { basil: Basil }) {
  const { data, reload } = useData<FocusState>("/api/focus", basil.version, 60000);
  if (!data?.active) return null;
  const end = async () => {
    try {
      const out = await post<FocusState>("/api/focus/stop");
      toast(out.summary || "Focus over: nothing was held", { icon: "focus", tone: "done" });
    } catch { toast("Couldn't end focus", { tone: "warn" }); }
    await reload();
  };
  const chip = (
    <button className="chip chip-glow mt-2 inline-flex items-center gap-1.5" onClick={() => void end()}
      title="Non-urgent notices are held until this ends. Tap to end it now.">
      {data.start && data.until
        ? <FocusRing start={data.start} until={data.until} size={16} stroke={2.5} label onDone={() => void reload()} />
        : <Icon name="focus" size={13} />}
      <span>{data.label ? `Focus: ${data.label}` : "Focus"}</span><span className="text-faint">· end</span>
    </button>
  );
  if (!data.pick_up) return chip;
  return (
    <div className="flex flex-col items-center">
      {chip}
      {/* where he stopped last time on this, from his own focus log, decisions, loops and plan */}
      <p className="mt-1.5 max-w-md text-center text-[12px] leading-snug text-dim">{data.pick_up}</p>
    </div>
  );
}

/** Wraps the orb: a long press fans the quick actions out on an arc above it; a tap elsewhere closes them. */
export default function RadialMenu({ basil, children, arc = [200, 340] }: {
  basil: Basil; children: React.ReactNode; arc?: [number, number];
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const timer = useRef<number | undefined>(undefined);
  const focus = useData<FocusState>("/api/focus", basil.version, 60000).data;
  const actions = ACTIONS.map((a) => (a.key === "focus" && focus?.active ? END_FOCUS : a));
  const spots = radialSpots(actions.length, 92, arc[0], arc[1]);
  const start = () => { timer.current = window.setTimeout(() => { setOpen(true); navigator.vibrate?.(15); }, LONG_PRESS_MS); };
  const cancel = () => window.clearTimeout(timer.current);
  // keyboard: the "Quick actions" button opens the fan, focus moves to the first one, Escape closes and goes back
  const trigger = useRef<HTMLButtonElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (open) first.current?.focus(); }, [open]);
  const run = async (a: QuickAction) => {
    setBusy(a.key);
    try {
      const out = await a.run(basil);
      const said: Said = typeof out === "string" ? { text: out, warn: false } : out;
      if (said.text) { toast(said.text, { icon: a.icon, tone: said.warn ? "warn" : "done" }); await basil.refresh(); }
    }
    catch { toast(`${a.label} didn't go through`, { tone: "warn" }); }
    finally { setBusy(""); setOpen(false); }
  };
  return (
    <div className="relative" onPointerDown={start} onPointerUp={cancel} onPointerLeave={cancel}
      onContextMenu={(e) => { e.preventDefault(); setOpen(true); }}
      onKeyDown={(e) => { if (open && e.key === "Escape") { e.stopPropagation(); setOpen(false); trigger.current?.focus(); } }}
      title={focus?.active && focus.text ? `${focus.text} · hold to end` : "Hold for quick actions"}>
      {children}
      <button ref={trigger} type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className="chip sr-only focus:not-sr-only focus:absolute focus:left-1/2 focus:top-full focus:z-40 focus:-translate-x-1/2 focus:whitespace-nowrap">
        Quick actions
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} />
          {actions.map((a, i) => (
            <button key={a.key} ref={i === 0 ? first : undefined} disabled={!!busy} onClick={() => void run(a)}
              className="absolute left-1/2 top-1/2 z-40 flex h-14 w-14 -translate-x-1/2 -translate-y-1/2 flex-col items-center justify-center gap-0.5 rounded-full border border-glow/30 bg-panel/95 text-[11px] text-dim shadow-[0_8px_24px_rgba(0,0,0,0.45)] backdrop-blur animate-rise hover:text-glow disabled:opacity-60"
              style={{ marginLeft: spots[i].x, marginTop: spots[i].y }}>
              <Icon name={a.icon} size={17} className="text-glow" />
              {a.label}
            </button>
          ))}
        </>
      )}
    </div>
  );
}
