import { Suspense, useEffect, useState, type ReactNode } from "react";

export type Section = { key: string; label: string; badge?: number; render: () => ReactNode };

const storeKey = (id: string) => `basil.section.${id}`;

/** Ask a page to open on one of its sections (used by deep links like "Go to Memory"). */
export function openSection(page: string, section: string) {
  try { localStorage.setItem(storeKey(page), section); } catch { /* private mode */ }
  window.dispatchEvent(new CustomEvent("basil:section", { detail: { page, section } }));
}

/** Set by the "Set up the free model" button: that click also runs the panel's first check, which finds the next step. */
export const modelSetup = { asked: false };

/** The chat's "Set up the free model": Settings, scrolled to "Runs on this PC" once that card is there. */
export function openModelSetup() {
  modelSetup.asked = true;
  openSection("Basil", "settings");
  window.dispatchEvent(new CustomEvent("basil:tab", { detail: "Basil" }));
  let tries = 30;
  const find = () => {
    const card = document.getElementById("runs-on-this-pc");
    if (card) card.scrollIntoView({ block: "start" });
    else if (tries--) setTimeout(find, 100);
  };
  setTimeout(find, 100);
}

/** One page, several views: a segmented control on top and only the chosen view mounted.
 *  Keeps each page to one thing on screen instead of a long stack of panels. */
export default function Sections({ id, items }: { id: string; items: Section[] }) {
  const [active, setActive] = useState(() => {
    try {
      const saved = localStorage.getItem(storeKey(id));
      if (saved && items.some((s) => s.key === saved)) return saved;
    } catch { /* private mode */ }
    return items[0].key;
  });
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent<{ page: string; section: string }>).detail;
      if (d?.page === id && items.some((s) => s.key === d.section)) setActive(d.section);
    };
    window.addEventListener("basil:section", on);
    return () => window.removeEventListener("basil:section", on);
  }, [id, items]);
  const pick = (key: string) => {
    setActive(key);
    try { localStorage.setItem(storeKey(id), key); } catch { /* private mode */ }
  };
  const current = items.find((s) => s.key === active) ?? items[0];
  return (
    <div className="flex min-w-0 flex-col gap-4 [overflow-wrap:anywhere]">
      {/* max-w-full: without a cap the strip took its full width (523 px on a phone), so instead of scrolling
          inside itself it pushed the whole page sideways when a tab near the end was tapped */}
      <div className="seg max-w-full self-start overflow-x-auto" role="tablist">
        {items.map((s) => (
          <button key={s.key} role="tab" aria-selected={s.key === current.key} data-active={s.key === current.key}
            onClick={() => pick(s.key)} className="relative whitespace-nowrap">
            {s.label}
            {!!s.badge && <span className="ml-1.5 rounded-full bg-warn px-1.5 text-[10px] font-semibold text-ink">{s.badge}</span>}
          </button>
        ))}
      </div>
      <div key={current.key} className="min-w-0">
        <Suspense fallback={<div className="deck-card h-48 animate-pulse" />}>{current.render()}</Suspense>
      </div>
    </div>
  );
}
