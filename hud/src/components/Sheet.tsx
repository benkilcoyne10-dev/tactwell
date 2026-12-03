import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import Icon from "./Icon";

const TABBABLE = 'a[href], button, input, select, textarea, summary, [tabindex]:not([tabindex="-1"])';

/** Bubble Card-style pop-up: a bottom sheet on phones, a centered glass panel on desktop.
 * Esc, the backdrop or the close button dismiss it. Focus moves in on open, Tab stays inside, and closing puts
 * focus back where it was. */
export default function Sheet({ open, onClose, title, eyebrow, children }: {
  open: boolean; onClose: () => void; title: string; eyebrow?: string; children: React.ReactNode;
}) {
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
      if (e.key === "Escape") onClose();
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
  if (!open) return null;
  // Portal to <body>: glass cards use backdrop-filter, which would otherwise trap position:fixed inside them.
  return createPortal(
    <div ref={box} tabIndex={-1} className="fixed inset-0 z-40 outline-none flex items-end justify-center bg-black/55 backdrop-blur-[3px] sm:items-center sm:p-6"
      onClick={onClose} role="dialog" aria-modal="true" aria-label={title}>
      <div onClick={(e) => e.stopPropagation()}
        className="deck-card deck-card-glow sheet-in max-h-[86dvh] w-full overflow-y-auto rounded-b-none p-5 pb-[calc(20px+env(safe-area-inset-bottom))] sm:max-w-lg sm:rounded-b-xl sm:pb-5">
        <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-white/15 sm:hidden" />
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            {eyebrow && <div className="deck-eyebrow">{eyebrow}</div>}
            <h3 className="deck-display mt-1 text-[19px] leading-snug">{title}</h3>
          </div>
          <button className="btn-ghost -mr-2 -mt-1 p-2" onClick={onClose} aria-label="Close"><Icon name="close" size={16} /></button>
        </div>
        <div className="mt-3">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
