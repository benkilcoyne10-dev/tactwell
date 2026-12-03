import { useState } from "react";
import { api } from "../api";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Pending = { id: string; what: string; who: string; due: string; said: string };

function dueLabel(iso: string): string {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00`);
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  const days = Math.round((d.getTime() - today.getTime()) / 86400000);
  if (days === 0) return "due today";
  if (days === 1) return "due tomorrow";
  return `due ${d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}`;
}

/** "Track that?": a promise the user just made in chat ("I'll send Dana the deck tomorrow"), one tap to make it an
 * open loop. Shows only the latest one, only while it's waiting, and never asks about the same words twice. */
export default function PromiseAsk({ version }: { version: number }) {
  const { data, reload } = useData<{ pending: Pending[] }>("/api/promises", version);
  const [busy, setBusy] = useState(false);
  const p = (data?.pending ?? []).slice(-1)[0];
  if (!p) return null;

  const answer = async (track: boolean) => {
    setBusy(true);
    try {
      await api(`/api/promises/${encodeURIComponent(p.id)}`, { method: "POST", json: { track } });
      if (track) toast(`Tracking: ${p.what}`, { tone: "done" });
      await reload();
    } catch (e) {
      toast((e as Error).message, { tone: "alert" });
    } finally {
      setBusy(false);
    }
  };

  const detail = [p.who && `for ${p.who}`, dueLabel(p.due)].filter(Boolean).join(" · ");
  return (
    <div className="flex gap-3 pl-9 animate-rise">
      <div className="deck-card flex max-w-[88%] flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2.5">
        <Icon name="send" size={15} className="shrink-0 text-glow" />
        <span className="min-w-0 flex-1 text-[13.5px] leading-snug">
          <span className="text-dim">Track that? </span>
          <span className="font-medium text-text">{p.what}</span>
          {detail && <span className="block text-[12px] text-faint">{detail}</span>}
        </span>
        <span className="flex shrink-0 gap-1.5">
          <button className="btn btn-primary px-3 py-1.5 text-[12.5px]" disabled={busy} onClick={() => void answer(true)}>Track</button>
          <button className="btn btn-ghost px-3 py-1.5 text-[12.5px]" disabled={busy} onClick={() => void answer(false)}>No</button>
        </span>
      </div>
    </div>
  );
}
