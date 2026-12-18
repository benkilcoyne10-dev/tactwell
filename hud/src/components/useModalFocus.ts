import { useEffect, useRef } from "react";

const TABBABLE = 'a[href], button, input, select, textarea, summary, [tabindex]:not([tabindex="-1"])';

/** Keyboard focus for anything that covers the page: it moves in on open, Tab stays inside, closing puts it back
 * where it was, and Escape closes when `onClose` is given. Put the ref on the covering element, with tabIndex -1. */
export function useModalFocus(open: boolean, onClose?: () => void) {
  const box = useRef<HTMLDivElement>(null);
  // noted during render: an autoFocus field inside the sheet takes focus before any effect runs
  const opener = useRef<Element | null>(null);
  if (!open) opener.current = null;
  else opener.current ??= document.activeElement;
  useEffect(() => {
    if (!open) return;
    const back = opener.current;
    if (!box.current?.contains(document.activeElement)) box.current?.focus();
    return () => { if (back instanceof HTMLElement && back.isConnected) back.focus({ preventScroll: true }); };
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose?.();
      const el = box.current, at = document.activeElement;
      // <body> counts as inside: a button that disables itself while busy drops focus there
      if (e.key !== "Tab" || !el || !(at === document.body || el.contains(at))) return;
      const stops = Array.from(el.querySelectorAll<HTMLElement>(TABBABLE))
        .filter((s) => !s.matches(":disabled") && s.getClientRects().length > 0);
      const first = stops[0], last = stops[stops.length - 1];
      const leaving = at === document.body || (e.shiftKey ? at === first || at === el : at === last);
      if (!leaving) return;
      e.preventDefault();
      (e.shiftKey ? last : first)?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  return box;
}
