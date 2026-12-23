import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { post } from "../api";
import { transit } from "../motion";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { useModalFocus } from "./useModalFocus";

type Item = { id: number; ids: number[]; text: string; ts: number; time: string; seen: boolean; held: boolean; spoken: boolean; count: number };
type Group = { kind: string; label: string; tab: string; items: Item[] };
type Day = { key: string; label: string; unseen: number; ids: number[]; groups: Group[] };
export type Drawer = { unseen: number; days: Day[] };

/** The bell in the header (with the unseen count) and the pull-down drawer it opens: every notice from the
 * last week grouped by day and kind, a tap on one opens the screen it's about, and "mark all seen" per day or
 * for everything. On phones, a swipe down on the header opens it too. */
export default function NotificationDrawer({ basil, onTab, swipeTarget }: {
  basil: Basil; onTab: (tab: string) => void; swipeTarget?: React.RefObject<HTMLElement | null>;
}) {
  const [open, setOpen] = useState(false);
  const { data, reload } = useData<Drawer>("/api/notifications/drawer", basil.version, 5 * 60000);
  const unseen = data?.unseen ?? 0;

  const close = () => transit(() => setOpen(false));
  const box = useModalFocus(open, close);

  // pull down on the header to open, like a phone's own notification shade
  const startY = useRef<number | null>(null);
  useEffect(() => {
    const el = swipeTarget?.current;
    if (!el) return;
    const down = (e: TouchEvent) => { startY.current = e.touches[0]?.clientY ?? null; };
    const move = (e: TouchEvent) => {
      if (startY.current === null) return;
      if ((e.touches[0]?.clientY ?? 0) - startY.current > 48) { startY.current = null; setOpen(true); }
    };
    const up = () => { startY.current = null; };
    el.addEventListener("touchstart", down, { passive: true });
    el.addEventListener("touchmove", move, { passive: true });
    el.addEventListener("touchend", up);
    return () => { el.removeEventListener("touchstart", down); el.removeEventListener("touchmove", move); el.removeEventListener("touchend", up); };
  }, [swipeTarget]);

  const markSeen = async (ids: number[] | null) => {
    try {
      await post("/api/notifications/seen", ids ? { ids } : {});
      await reload();
    } catch { toast("Couldn't mark those seen", { tone: "warn" }); }
  };
  const go = (g: Group, it: Item) => {
    if (!it.seen) void post("/api/notifications/seen", { ids: it.ids }).then(() => reload()).catch(() => {});
    setOpen(false);
    onTab(g.tab);
  };

  return (
    <>
      <button aria-haspopup="dialog" className={`chip tap relative ${unseen ? "chip-glow" : ""} hover:brightness-125`} onClick={() => setOpen(true)}
        title={unseen ? `${unseen} unseen notice${unseen === 1 ? "" : "s"}` : "Notifications"} aria-label={unseen ? `Notifications, ${unseen} unseen` : "Notifications"}>
        <Icon name="bell" size={14} />
        {unseen > 0 && <span className="font-semibold tabular-nums">{unseen > 99 ? "99+" : unseen}</span>}
      </button>
      {open && createPortal(
        <div ref={box} tabIndex={-1} className="fixed inset-0 z-40 bg-black/55 outline-none backdrop-blur-[3px]" style={{ viewTransitionName: "drawer" }} onClick={close} role="dialog"
          aria-modal="true" aria-label="Notifications">
          <div onClick={(e) => e.stopPropagation()}
            className="deck-card deck-card-glow drawer-in mx-auto max-h-[80dvh] w-full max-w-xl overflow-y-auto rounded-t-none p-4 pt-[calc(16px+env(safe-area-inset-top))] sm:mt-3 sm:rounded-t-3xl">
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <div className="deck-eyebrow">Last 7 days</div>
                <h3 className="deck-display mt-0.5 text-[19px]">Notifications</h3>
              </div>
              {unseen > 0 && <button className="btn" onClick={() => void markSeen(null)}>Mark all seen</button>}
              <button className="btn-ghost -mr-2 p-2" onClick={close} aria-label="Close"><Icon name="close" size={16} /></button>
            </div>
            {!data?.days.length && <p className="mt-4 text-sm text-dim">Nothing in the last week. {NAME} only speaks up when something needs you.</p>}
            {data?.days.map((d) => (
              <section key={d.key} className="mt-4">
                <div className="flex items-center gap-2 border-b border-white/[0.05] pb-1">
                  <span className="label">{d.label}</span>
                  {d.unseen > 0 && <>
                    <span className="text-[11px] text-glow">{d.unseen} new</span>
                    <button className="ml-auto text-[11px] text-faint hover:text-glow" onClick={() => void markSeen(d.ids)}>mark seen</button>
                  </>}
                </div>
                {d.groups.map((g) => (
                  <div key={g.label} className="mt-2">
                    <div className="text-[12px] font-semibold text-faint">{g.label}</div>
                    <ul className="mt-1 space-y-0.5">
                      {g.items.map((it) => (
                        <li key={it.id}>
                          <button onClick={() => go(g, it)} title={`Open ${g.tab}`}
                            className={`flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-[14px] leading-snug hover:bg-white/[0.04] ${it.seen ? "text-dim" : ""}`}>
                            <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${it.seen ? "bg-transparent" : "bg-glow"}`} />
                            {!it.seen && <span className="sr-only">New:</span>}
                            <span className="flex-1">{it.text}{it.count > 1 && <span className="ml-1 text-faint">×{it.count}</span>}</span>
                            <span className="shrink-0 text-[11px] text-faint">{it.held ? "held · " : ""}{it.time}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </section>
            ))}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
