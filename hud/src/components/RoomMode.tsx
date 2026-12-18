import { NAME } from "../brand";
import { hm } from "../clock";
import { useEffect, useState } from "react";
import { post } from "../api";
import { timerLabel } from "../lib";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import TimerNews from "./TimerNews";
import { toast } from "./Toasts";
import { useData } from "./useData";
import GymGlance from "./GymGlance";
import ShoppingCard from "./ShoppingCard";
import { useEscape } from "./useEscape";

type Tile = { id: string; kind: "timer" | "ask" | "protocol"; label: string; icon: string; seconds?: number; prefill?: string; protocol?: string };
type Timer = { id: number; label: string; due_at: number; left_s: number };
type Room = { key: string; label: string; icon: string; blurb: string; tiles: Tile[]; timers: Timer[]; tag_url: string;
  session?: { client: string } | null; shopping?: string[] };

/** An NFC sticker's room (?room=gym / ?room=kitchen): big one-tap tiles for what you do there, and the
 * timers already running, counting down. Tiles start a timer, run a lights-only protocol, or start a message. */
export default function RoomMode({ basil, room, onClose }: { basil: Basil; room: string; onClose: () => void }) {
  useEscape(onClose);
  const { data, error, reload } = useData<Room>(`/api/rooms/${encodeURIComponent(room)}`, basil.version, 15000);
  const [now, setNow] = useState(() => Date.now() / 1000);
  // the gym sticker can open straight into the ten-foot view (?room=gym&big)
  const [glance, setGlance] = useState(() => room === "gym" && new URLSearchParams(location.search).has("big"));
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now() / 1000), 500); return () => window.clearInterval(id); }, []);

  const tap = (t: Tile) => {
    if (t.kind === "timer") {
      void post(`/api/rooms/${room}/timer`, { tile: t.id }).then(() => { toast(`${t.label} started`, { icon: "bell", tone: "done" }); void reload(); })
        .catch((e: Error) => toast(e.message));
    } else if (t.kind === "protocol" && t.protocol) {
      void post(`/api/protocols/${t.protocol}`).then(() => { toast(`${t.label} on`, { icon: t.icon, tone: "done" }); basil.refresh(); });
    } else if (t.kind === "ask") {
      onClose();
      setTimeout(() => window.dispatchEvent(new CustomEvent("basil:prefill", { detail: t.prefill ?? "" })), 120);
    }
  };

  if (error) {
    return (
      <div className="fixed inset-0 z-[70] grid place-items-center bg-ink p-6 text-center">
        <div><p className="text-dim">There's no “{room}” room mode yet.</p><button className="btn mt-4" onClick={onClose}>Open {NAME}</button></div>
      </div>
    );
  }
  const timers = (data?.timers ?? []).map((t) => ({ ...t, left: t.due_at - now })).filter((t) => t.left > -3);
  return (
    <div className="fixed inset-0 z-[70] flex flex-col bg-ink p-5 animate-rise" role="dialog" aria-label={`${data?.label ?? room} mode`}>
      <div className="flex items-center gap-3">
        {data && <Icon name={data.icon} size={22} className="text-glow" />}
        <div className="min-w-0">
          <div className="deck-display text-[24px] leading-tight">{data?.label ?? "…"}</div>
          <div className="text-[12.5px] text-faint">{hm(now * 1000)}
            {data?.session ? ` · session with ${data.session.client}` : ""}</div>
        </div>
        {room === "gym" && <button className="btn ml-auto" onClick={() => setGlance(true)} title="Huge text, readable from ten feet">Glance</button>}
        <button className={`btn-ghost ${room === "gym" ? "" : "ml-auto"}`} onClick={onClose} aria-label="Leave room mode"><Icon name="close" size={18} /></button>
      </div>
      {glance && <GymGlance basil={basil} onClose={() => setGlance(false)} />}

      <TimerNews timers={glance ? [] : timers} />
      {timers.length > 0 && (
        <div className="mt-5 flex flex-wrap gap-3">
          {timers.map((t) => (
            <div key={t.id} className={`deck-card px-4 py-3 ${t.left <= 10 ? "deck-card-glow" : ""}`}>
              <div className="font-mono text-[34px] leading-none tabular-nums">{t.left <= 0 ? "done" : timerLabel(t.left)}</div>
              <div className="mt-1 text-[12px] text-dim">{t.label}</div>
            </div>
          ))}
        </div>
      )}

      {!!data?.shopping?.length && (
        <ShoppingCard items={data.shopping} reload={reload} className="mt-5 max-h-[38vh]" />
      )}

      <div className="mt-5 grid flex-1 auto-rows-fr grid-cols-2 gap-3 sm:grid-cols-3">
        {(data?.tiles ?? []).map((t) => (
          <button key={t.id} onClick={() => tap(t)}
            className="deck-card flex min-h-[96px] flex-col items-center justify-center gap-2 text-center transition-colors active:bg-raised">
            <Icon name={t.icon} size={26} className={t.kind === "timer" ? "text-glow" : "text-dim"} />
            <span className="text-[16px] font-medium">{t.label}</span>
          </button>
        ))}
      </div>
      {data && <p className="mt-3 text-center text-[11px] text-faint">{data.blurb} Sticker link: <span className="font-mono">{data.tag_url}</span></p>}
    </div>
  );
}
