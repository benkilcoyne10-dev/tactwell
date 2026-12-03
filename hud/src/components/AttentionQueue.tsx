import { useState } from "react";
import { api } from "../api";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

export type AttentionItem = {
  key: string; kind: "confirmation" | "loop" | "keydate" | "package"; icon: string; title: string; detail: string;
  tone: "" | "warn"; action?: { label: string; method: string; path: string }; open?: string;
};

/** Leave the wall display for a HUD page (chat, Today), keeping kiosk and token flags. */
export function openHud(target: string) {
  const u = new URL(location.href);
  u.searchParams.delete("ambient");
  new URLSearchParams(target.replace(/^\?/, "")).forEach((v, k) => u.searchParams.set(k, v));
  location.assign(u.toString());
}

/** The wall display as a notification center: only what needs the user (a yes waiting, loops due, deadlines
 * within 3 days, late packages), each one tap to act. Hidden entirely when nothing does. */
export default function AttentionQueue({ version, variant = "wall", exclude = [], onOpen }: {
  version: number; variant?: "wall" | "deck"; exclude?: AttentionItem["kind"][];
  /** Today passes its own tab switch so a tap stays in the app instead of reloading it. */
  onOpen?: (target: string) => void;
}) {
  const { data, reload } = useData<{ items: AttentionItem[] }>("/api/attention", version, 60000);
  const [busy, setBusy] = useState("");
  const items = (data?.items ?? []).filter((i) => !exclude.includes(i.kind));
  if (!items.length) return null;
  const deck = variant === "deck";
  const open = onOpen ?? openHud;

  const act = async (it: AttentionItem) => {
    if (!it.action) return;
    setBusy(it.key);
    try {
      await api(it.action.path, { method: it.action.method, json: {} });
      toast(it.kind === "loop" ? `Closed: ${it.title}` : it.kind === "package" ? "Package dismissed" : "Cancelled", { tone: "done" });
      await reload();
    } catch (e) {
      toast((e as Error).message, { tone: "alert" });
    } finally {
      setBusy("");
    }
  };

  return (
    <div className={deck ? "deck-card p-5" : "rounded-3xl border border-warn/20 bg-black/35 p-5 backdrop-blur-md"}
      onClick={(e) => e.stopPropagation()}>
      <div className={deck ? "mb-2 flex items-center gap-2" : "mb-3 flex items-center gap-2 text-[13px] font-semibold uppercase tracking-[0.18em] text-warn"}>
        {deck ? <><span className="deck-eyebrow text-warn">Right now</span><span className="chip chip-warn">{items.length}</span></>
          : <><span className="dot bg-warn" /> Needs you · {items.length}</>}
      </div>
      <ul className={`flex flex-col ${deck ? "gap-0.5" : "gap-2"}`}>
        {items.slice(0, 5).map((it) => (
          <li key={it.key} className="flex items-center gap-3">
            <button className={`flex min-w-0 flex-1 items-center gap-3 text-left hover:bg-white/[0.04] ${deck ? "rounded-xl px-2 py-2" : "rounded-2xl px-2 py-1.5"}`}
              onClick={() => (it.open ? open(it.open) : void act(it))} disabled={!it.open && !it.action}>
              <Icon name={it.icon} size={deck ? 15 : 20} className={it.tone === "warn" ? "text-warn" : "text-dim"} />
              <span className="min-w-0">
                <span className={`block truncate leading-snug ${deck ? "text-[13.5px] font-medium" : "text-[18px]"}`}>{it.title}</span>
                <span className={`block ${deck ? "text-[12px]" : "text-[13px]"} ${it.tone === "warn" ? "text-warn/80" : "text-faint"}`}>{it.detail}</span>
              </span>
            </button>
            {it.action && (
              <button className={`btn btn-ghost shrink-0 ${deck ? "px-3 py-1.5 text-[12.5px]" : "px-4 py-2 text-[14px]"}`} disabled={busy === it.key} onClick={() => void act(it)}>
                {busy === it.key ? "…" : it.action.label}
              </button>
            )}
          </li>
        ))}
      </ul>
      {items.length > 5 && <div className="mt-2 px-2 text-[13px] text-faint">+{items.length - 5} more on Today</div>}
    </div>
  );
}
