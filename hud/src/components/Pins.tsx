import { useEffect, useState } from "react";
import { post } from "../api";
import { pinText, untilWords } from "../pinning";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Pin = { id: string; text: string; sub: string; tab: string; kind: string; until: string };
const PINS_EVENT = "basil:pins";
const PINNABLE = ".deck-card, .panel, .chip, [data-pin]";
const SKIP = "input, textarea, select, [contenteditable], a[href], [data-pinned], .no-pin";

/** What the user pinned, at the top of Today until the next morning: tap to go back to where it came from. */
export function PinnedStrip({ version, onTab }: { version: number; onTab: (tab: string) => void }) {
  const { data, reload } = useData<{ pins: Pin[] }>("/api/pins", version, 5 * 60000);
  useEffect(() => {
    const changed = () => void reload();
    window.addEventListener(PINS_EVENT, changed);
    return () => window.removeEventListener(PINS_EVENT, changed);
  }, [reload]);
  const pins = (data?.pins ?? []).slice().reverse(); // newest first
  if (!pins.length) return null;
  const unpin = async (p: Pin) => {
    try { await post(`/api/pins/${p.id}/remove`); } catch { toast("Couldn't unpin that", { tone: "warn" }); }
    void reload();
  };
  return (
    <section className="flex flex-col gap-2" aria-label="Pinned to Today" data-pinned>
      {pins.map((p) => (
        <div key={p.id} className="deck-card flex items-start gap-3 px-4 py-3 animate-rise">
          <Icon name="pin" size={14} className="mt-0.5 shrink-0 text-glow" />
          <button className="min-w-0 flex-1 text-left" disabled={!p.tab || p.tab === "Today"}
            onClick={() => onTab(p.tab)} title={p.tab && p.tab !== "Today" ? `Open ${p.tab}` : undefined}>
            <p className="text-[13.5px] leading-snug">{p.text}</p>
            {p.sub && <p className="mt-0.5 text-[11.5px] leading-snug text-faint">{p.sub}</p>}
          </button>
          <button className="shrink-0 whitespace-nowrap text-[11px] text-faint hover:text-text" onClick={() => void unpin(p)}
            aria-label={`Unpin ${p.text}`}>Unpin</button>
        </div>
      ))}
    </section>
  );
}

/** Long-press (phone) or right-click (desktop) any card, chip or note: "Pin to Today" or copy its text.
 *  Links, text fields and pinned items keep the browser's own menu. */
export default function PinMenu({ tab }: { tab: string }) {
  const [menu, setMenu] = useState<{ x: number; y: number; text: string; sub: string } | null>(null);
  useEffect(() => {
    const open = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target || target.closest(SKIP)) return;
      const el = target.closest<HTMLElement>(PINNABLE);
      if (!el) return;
      const got = pinText(el.dataset.pin ?? el.innerText);
      if (!got.text) return;
      e.preventDefault();
      setMenu({ x: Math.max(8, Math.min(e.clientX, window.innerWidth - 200)), y: Math.max(8, Math.min(e.clientY, window.innerHeight - 140)), ...got });
      navigator.vibrate?.(10);
    };
    const close = () => setMenu(null);
    document.addEventListener("contextmenu", open);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("contextmenu", open);
      window.removeEventListener("resize", close);
    };
  }, []);
  useEffect(() => {
    if (!menu) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(null); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [menu]);
  if (!menu) return null;
  const pin = async () => {
    try {
      const p = await post<Pin>("/api/pins", { text: menu.text, sub: menu.sub, tab });
      toast(`Pinned to Today ${untilWords(p.until, new Date())}`, { icon: "pin", tone: "done" });
      window.dispatchEvent(new Event(PINS_EVENT));
    } catch { toast("Couldn't pin that", { tone: "warn" }); }
    setMenu(null);
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText([menu.text, menu.sub].filter(Boolean).join("\n"));
      toast("Copied", { tone: "done" });
    } catch { toast("Couldn't copy that", { tone: "warn" }); }
    setMenu(null);
  };
  return (
    <>
      <div className="fixed inset-0 z-[80]" onClick={() => setMenu(null)} onContextMenu={(e) => { e.preventDefault(); setMenu(null); }} />
      <div role="menu" aria-label="Card actions" className="fixed z-[81] w-[190px] overflow-hidden rounded-xl border border-white/10 bg-raised shadow-2xl animate-rise"
        style={{ left: menu.x, top: menu.y }}>
        <p className="truncate px-3 pt-2.5 text-[11px] text-faint">{menu.text}</p>
        <button role="menuitem" autoFocus className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] hover:bg-white/5"
          onClick={() => void pin()}>
          <Icon name="pin" size={14} className="text-glow" /> Pin to Today
        </button>
        <button role="menuitem" className="flex w-full items-center gap-2 px-3 pb-2.5 pt-1.5 text-left text-[13px] text-dim hover:bg-white/5"
          onClick={() => void copy()}>
          <Icon name="tasks" size={14} /> Copy text
        </button>
      </div>
    </>
  );
}
