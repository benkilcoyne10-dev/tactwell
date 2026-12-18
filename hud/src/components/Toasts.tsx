import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { soundFor } from "../ambience";
import { play } from "../sounds";
import { keepToasts, toastMs } from "../lib";

type Toast = { key: string; text: string; tone: "alert" | "warn" | "info" | "done"; icon: string;
  fix?: { label: string; device: Record<string, unknown> }; sticky: boolean; alertKey?: string; undo?: number };

const KIND_ICON: Record<string, string> = {
  checkin: "tasks", reminder: "activity", scout: "skills", budget: "shield", gym: "gym", briefing: "sun",
};

/** Show a toast from anywhere in the HUD: what a button did, or why it couldn't. */
export function toast(text: string, opts: { tone?: Toast["tone"]; icon?: string } = {}) {
  window.dispatchEvent(new CustomEvent("basil:toast", { detail: { text, ...opts } }));
}

/** The device call for a safe suggested step (close the garage, lock a door, light on). Never unlocks or opens. */
function fixFor(action: { tool?: string; args?: Record<string, unknown> } | null | undefined): Toast["fix"] {
  if (!action?.tool) return undefined;
  const a = action.args ?? {};
  if (action.tool === "set_garage" && a.open === false) return { label: "Close it", device: { kind: "garage", open: false } };
  if (action.tool === "set_lock" && a.locked === true) return { label: "Lock it", device: { kind: "lock", door: a.door, locked: true } };
  if (action.tool === "set_light" && a.on === true) return { label: "Light on", device: { kind: "light", room: a.room, on: true } };
  return undefined;
}

/** Live alerts and notices in the corner, with a one-tap fix when Basil only suggested one. */
/** lift: the phone's More sheet is open, so they sit near the top instead of over its last row. */
export default function Toasts({ basil, lift = false }: { basil: Basil; lift?: boolean }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seen = useRef<Set<string>>(new Set());
  const started = useRef(Date.now() / 1000);

  useEffect(() => {
    const fresh: Toast[] = [];
    for (const ev of basil.events) {
      const key = `${ev.topic}:${ev.id ?? ev.ts}`;
      if (seen.current.has(key)) break; // events are newest first; stop at the first one already handled
      seen.current.add(key);
      if ((ev.ts ?? 0) < started.current - 2) continue; // don't replay history on page load
      const d = ev.data ?? {};
      if (ev.topic === "autonomy.reacted") {
        const anomaly = (d.anomaly ?? {}) as { key?: string; severity?: string; action?: { tool?: string; args?: Record<string, unknown> } };
        const acted = Boolean(d.acted);
        fresh.push({ key, text: String(d.text ?? ""), icon: acted ? "shield" : "activity", sticky: !acted && anomaly.severity === "alert",
          tone: acted ? "done" : anomaly.severity === "alert" ? "alert" : "warn", fix: acted ? undefined : fixFor(anomaly.action),
          alertKey: acted ? undefined : anomaly.key });
      } else if (ev.topic === "alert.escalated") {
        fresh.push({ key, text: String(d.text ?? ""), icon: "activity", sticky: true, tone: Number(d.step) >= 2 ? "alert" : "warn",
          fix: fixFor(d.action as { tool?: string; args?: Record<string, unknown> }), alertKey: String(d.key ?? "") });
      } else if (ev.topic === "undo.recorded" && d.undoable && !["chat", "hud", "hud_button"].includes(String(d.source))) {
        // something Basil did by voice or on his own: one tap puts it back (the chat already shows its own)
        fresh.push({ key, text: `Done: ${String(d.label ?? "")}`, icon: "spark", tone: "done", sticky: false, undo: Number(d.id) });
      } else if (ev.topic === "staff.report" && d.kind !== "spice" && d.kind !== "hunt" && d.kind !== "watch") {
        // a staff report: who finished and the first line (the Team page has the rest; the spice has its own card;
        // a hunt is quiet until it finds something, and a find arrives as its own notification; so is Garlic's
        // nightly watch, whose new "bad" finding arrives as a Security notification)
        const failed = d.status !== "done";
        fresh.push({ key, text: `${String(d.emoji ?? "")} ${String(d.name ?? "")}${failed ? " couldn't finish" : ""}: ${String(d.headline ?? "")}`.trim(),
          icon: "spark", tone: failed ? "warn" : "done", sticky: false });
      } else if (ev.topic === "staff.hired") {
        fresh.push({ key, text: `${String(d.emoji ?? "")} New on ${NAME}'s staff: ${String(d.name ?? "")}, ${String(d.title ?? "")}`.trim(),
          icon: "spark", tone: "info", sticky: false });
      } else if (ev.topic === "notification" && d.kind !== "anomaly" && !d.manual) { // manual: the asker shows it
        fresh.push({ key, text: String(d.text ?? ""), icon: KIND_ICON[String(d.kind)] ?? "spark", tone: "info", sticky: false });
      }
    }
    if (fresh.length) {
      setToasts((t) => keepToasts([...fresh.reverse(), ...t]));
      const sound = soundFor(fresh.map((f) => f.tone), false);
      if (sound) play(sound);
    }
  }, [basil.events]);

  useEffect(() => {
    const onToast = (e: Event) => {
      const d = (e as CustomEvent<{ text?: string; tone?: Toast["tone"]; icon?: string }>).detail;
      if (!d?.text) return;
      const sound = soundFor([d.tone ?? "info"], true);
      if (sound) play(sound);
      const key = `local:${Date.now()}:${Math.random().toString(36).slice(2, 7)}`;
      setToasts((t) => keepToasts([{ key, text: d.text!, tone: d.tone ?? "info", icon: d.icon ?? "spark", sticky: false }, ...t]));
    };
    window.addEventListener("basil:toast", onToast);
    return () => window.removeEventListener("basil:toast", onToast);
  }, []);

  // one timer per toast, started when it appears: restarting them all on each new toast kept old ones up for good
  const timers = useRef(new Map<string, number>());
  const start = (t: Toast) => {
    const ms = toastMs(t);
    if (ms === null) return;
    clearTimeout(timers.current.get(t.key));
    timers.current.set(t.key, window.setTimeout(() => setToasts((all) => all.filter((x) => x.key !== t.key)), ms));
  };
  useEffect(() => {
    for (const t of toasts) if (!timers.current.has(t.key)) start(t);
  }, [toasts]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { timers.current.forEach(clearTimeout); timers.current.clear(); }, []);

  const close = (key: string) => setToasts((all) => {
    const t = all.find((x) => x.key === key);
    if (t?.alertKey) void post("/api/alerts/ack", { key: t.alertKey }).catch(() => {}); // seen it: stop escalating
    return all.filter((x) => x.key !== key);
  });
  if (!toasts.length) return null;
  const TONE: Record<Toast["tone"], string> = {
    alert: "border-bad/50 text-bad", warn: "border-warn/40 text-warn", info: "border-edge-strong text-glow", done: "border-glow/30 text-glow",
  };
  return (
    <div className={`pointer-events-none fixed ${lift ? "top-[calc(64px+env(safe-area-inset-top))] lg:top-auto" : "bottom-[calc(84px+env(safe-area-inset-bottom))]"} right-3 z-50 flex w-[min(380px,calc(100vw-1.5rem))] flex-col gap-2 lg:bottom-4 lg:right-4`} aria-live="polite">
      {toasts.map((t) => (
        <div key={t.key} role={t.tone === "alert" ? "alert" : "status"}
          onPointerEnter={() => clearTimeout(timers.current.get(t.key))} onPointerLeave={() => start(t)}
          className={`pointer-events-auto flex items-start gap-3 rounded-2xl border bg-panel/95 p-3.5 shadow-[0_18px_50px_-20px_rgba(0,0,0,0.9)] backdrop-blur animate-rise ${TONE[t.tone]}`}>
          <span className="mt-0.5"><Icon name={t.icon} size={17} /></span>
          <div className="min-w-0 flex-1">
            <p className="text-sm leading-snug text-text">{t.text}</p>
            {t.undo && (
              <button className="chip mt-2 py-0.5 text-xs"
                onClick={() => { close(t.key); // closed first: a second tap must not undo anything else
                  void post<{ text?: string; undone?: boolean }>("/api/undo", { id: t.undo })
                    .then((r) => { toast(r?.text || "Undone", { tone: r?.undone === false ? "warn" : "done" }); basil.refresh(); })
                    .catch(() => toast("Couldn't undo that", { tone: "warn" })); }}>
                Undo
              </button>
            )}
            {t.fix && (
              <button className="btn-primary mt-2 py-1 text-xs"
                onClick={() => void post("/api/device", t.fix!.device).then(() => { basil.refresh(); close(t.key); })}>
                {t.fix.label}
              </button>
            )}
            {t.alertKey && (
              <button className="chip mt-2 ml-2 py-0.5 text-xs"
                onClick={() => { const key = t.alertKey!; // quiet for an hour, not acknowledged: said again if still true
                  setToasts((all) => all.filter((x) => x.key !== t.key));
                  void post("/api/alerts/snooze", { key, minutes: 60 })
                    .then(() => toast("Snoozed for an hour", { tone: "done" }))
                    .catch(() => toast("Couldn't snooze that", { tone: "warn" })); }}>
                Snooze 1 h
              </button>
            )}
          </div>
          <button className="-m-2.5 rounded-lg p-3 text-faint hover:text-text" onClick={() => close(t.key)} aria-label="Dismiss"><Icon name="close" size={14} /></button>
        </div>
      ))}
    </div>
  );
}
