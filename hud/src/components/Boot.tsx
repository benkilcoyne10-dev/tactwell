import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { AppMark } from "./Orb";

const SEEN = "basil.booted";
const SKIP_MS = 60 * 60 * 1000; // a visit within the hour goes straight in
const BUDGET_MS = 1200; // the whole roll-call, start to fade
const ICON_ARC = 0.72; // the app icon's own lit arc: the start-up ends on exactly the icon
const HOLD_STEPS = 4; // the finished icon and "All systems online" stay a beat (~0.4 s) before the fade
const EXIT_MS = 170; // the fade out, quicker than anything arrives (--dur-exit)

type Line = { key: string; label: string; value: string; ok: boolean };
const SYS_ICON: Record<string, string> = {
  link: "shield", brain: "spark", google: "calendar", garmin: "activity", voice: "mic", push: "bell", house: "home",
  bluetooth: "bluetooth", spotify: "music",
};

function pretty(model?: string) {
  const m = model?.match(/^claude-([a-z]+)-(\d+)(?:-(\d+))?/);
  return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ""}` : model ?? "…";
}

function seenRecently(): boolean {
  try {
    const at = Number(localStorage.getItem(SEEN) ?? 0);
    return Date.now() - at < SKIP_MS;
  } catch { return true; }
}

/** The start-up (HUD 2.0): Basil's mark on the page's sky, its ring filling as his real systems (Google, Garmin,
 * voice, push, Home Assistant, from /api/systems) check in as chips, ending on exactly the app icon, all inside
 * 1.2 s. Skipped within an hour of the last one, with reduced motion, or on a tap. */
export default function Boot({ basil }: { basil: Basil }) {
  const [show, setShow] = useState(() => {
    try {
      if (seenRecently() || matchMedia("(max-width: 1023px)").matches) return false; // a phone opens straight on its day
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) return false;
      return true;
    } catch { return false; }
  });
  const [items, setItems] = useState<Line[] | null>(null);
  const [lines, setLines] = useState(0);
  const [leaving, setLeaving] = useState(false);
  const closing = useRef(false); // the hold, the fallback and a tap can all ask to close: fade once

  // the real checks; if they don't answer quickly, the splash just closes rather than make the user wait
  useEffect(() => {
    if (!show) return;
    const ctl = new AbortController();
    const t = window.setTimeout(() => ctl.abort(), 700);
    void api<{ items: Line[] }>("/api/systems", { signal: ctl.signal })
      .then((r) => setItems(r.items.map((i) => (i.key === "brain" && i.ok ? { ...i, value: pretty(i.value) } : i))))
      .catch(() => close())
      .finally(() => window.clearTimeout(t));
    return () => { ctl.abort(); window.clearTimeout(t); };
  }, [show]); // eslint-disable-line react-hooks/exhaustive-deps

  const all: Line[] = items ? [{ key: "link", label: "Link", value: basil.connected ? "secure" : "connecting", ok: basil.connected }, ...items] : [];
  const step = all.length ? Math.max(70, Math.floor((BUDGET_MS - 300) / (all.length + 1))) : 0;

  useEffect(() => {
    if (!show || !all.length) return;
    const id = window.setInterval(() => setLines((n) => n + 1), step);
    return () => window.clearInterval(id);
  }, [show, all.length, step]);

  useEffect(() => {
    if (!show) return;
    if (all.length && lines > all.length + HOLD_STEPS) close();
    const fallback = window.setTimeout(() => close(), 2500); // never block the HUD
    return () => window.clearTimeout(fallback);
  }, [lines, show]); // eslint-disable-line react-hooks/exhaustive-deps

  function close() {
    if (closing.current) return;
    closing.current = true;
    try { localStorage.setItem(SEEN, String(Date.now())); } catch { /* ignore */ }
    setLeaving(true);
    window.setTimeout(() => setShow(false), EXIT_MS);
  }
  if (!show) return null;
  const shown = all.slice(0, lines);
  const ok = all.filter((l) => l.ok).length;
  const done = all.length > 0 && lines > all.length;
  const hour = new Date().getHours();
  const greet = hour < 5 ? "Still up" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";

  return (
    <div className={`boot-canvas fixed inset-0 z-[70] grid cursor-pointer place-items-center ${leaving ? "boot-out" : ""}`} onClick={close}
      role="status" aria-label={`${NAME} starting`}>
      <div className="flex w-[min(380px,88vw)] flex-col items-center text-center">
        {/* the mark, its ring filling as each system checks in; it ends on the app icon's own arc */}
        <div className="boot-in rounded-3xl shadow-[0_30px_60px_-24px_rgba(0,0,0,0.95)]">
          <AppMark size={108} arc={all.length ? ICON_ARC * Math.min(1, lines / all.length) : 0.02} />
        </div>
        <div className="boot-in mt-6 font-[family-name:var(--font-display)] text-[32px] font-semibold leading-none tracking-[-0.035em]">{NAME}</div>
        <div className="boot-in mt-2 text-[15px] text-dim">{greet}, {basil.state?.user_name || "friend"}.</div>
        <ul className="mt-7 flex min-h-[68px] flex-wrap content-start justify-center gap-2" aria-label="Systems check">
          {shown.map((l) => (
            <li key={l.key} className="chip animate-rise py-1 text-[12.5px] text-text" title={`${l.label}: ${l.value}`}>
              <Icon name={SYS_ICON[l.key] ?? "spark"} size={13} className={l.ok ? "text-glow" : "text-faint"} />
              <span className={l.ok ? "" : "text-faint"}>{l.label}</span>
            </li>
          ))}
        </ul>
        <div className="mt-2 h-5 text-[13px] font-medium">
          {done && (
            <span className={`animate-rise ${ok === all.length ? "text-glow" : "text-dim"}`}>
              {ok === all.length ? "All systems online" : `${ok} of ${all.length} systems online`}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
