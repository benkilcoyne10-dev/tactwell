import { useEffect, useState } from "react";

/** Per-screen switches (this phone, this tablet), kept in localStorage: each screen decides for itself. */
export type Pref = "daylight" | "sounds" | "debrief" | "arc";
const DEFAULTS: Record<Pref, boolean> = { daylight: true, sounds: true, debrief: true, arc: false };
const EVENT = "basil:pref";
const key = (p: Pref) => `basil.pref.${p}`;

export function getPref(p: Pref): boolean {
  try {
    const v = localStorage.getItem(key(p));
    return v === null ? DEFAULTS[p] : v === "1";
  } catch {
    return DEFAULTS[p];
  }
}

/** The arc reactor theme is an attribute on <html>; index.css does the rest. */
function applyTheme(on = getPref("arc")): void {
  if (typeof document !== "undefined") document.documentElement.dataset.theme = on ? "arc" : "";
}
applyTheme();

export function setPref(p: Pref, on: boolean): void {
  try { localStorage.setItem(key(p), on ? "1" : "0"); } catch { /* private mode: this session only */ }
  if (p === "arc") applyTheme(on); // from `on`, so private mode still themes this session
  window.dispatchEvent(new CustomEvent(EVENT, { detail: { p, on } }));
}

export function usePref(p: Pref): [boolean, (on: boolean) => void] {
  const [value, setValue] = useState(() => getPref(p));
  useEffect(() => {
    const changed = (e: Event) => {
      const d = (e as CustomEvent<{ p: Pref; on: boolean }>).detail;
      if (d?.p === p) setValue(d.on);
    };
    window.addEventListener(EVENT, changed);
    return () => window.removeEventListener(EVENT, changed);
  }, [p]);
  return [value, (on: boolean) => setPref(p, on)];
}
