import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import { timeAgo } from "../lib";
import type { Basil } from "../useBasil";
import { EMPTY, useWit } from "../voice";
import { useAction, useData } from "./useData";
import { useGlide } from "../glide";
import { activityRows } from "../activity";

type Note = { id: number; ts: number; kind: string; text: string; spoken: number; held_for_quiet: number; seen: number };

/** What Basil told you or held for the morning (HUD 2.0: what's new first, six rows, the rest behind "More"),
 *  plus the raw event stream, folded away. */
export default function Notifications({ basil }: { basil: Basil }) {
  const notes = useData<Note[]>("/api/notifications?limit=100", basil.version);
  const wit = useWit(basil.version);
  const act = useAction();
  const [all, setAll] = useState(false);
  const [live, setLive] = useState(false);
  const rows = useGlide<HTMLUListElement>(); // older lines slide down under a new one
  const list = notes.data ?? [];
  const { shown, hidden } = activityRows(list, all);
  const fresh = list.filter((n) => !n.seen).length;
  const feedback = (n: Note, outcome: string) => void act.run(() => post(`/api/notifications/${n.id}/feedback`, { outcome }).then(() => notes.reload()));
  return (
    <div className="space-y-3">
      <div className="deck-card p-4">
        <div className="mb-2 flex items-baseline gap-2">
          <span className="deck-eyebrow">Notifications</span>
          {fresh > 0 && <span className="font-mono text-[11px] text-glow">{fresh} new</span>}
          {fresh > 0 && <button className="chip ml-auto py-1 text-[12px]" onClick={() => void act.run(() => post("/api/notifications/seen", {}).then(() => notes.reload()))}>Mark all seen</button>}
        </div>
        <ul ref={rows} className="space-y-2.5">
          {list.length === 0 && <li className="text-sm text-dim">{EMPTY.notifications(wit)}</li>}
          {shown.map((n) => (
            <li key={n.id} data-glide={n.id} className={n.seen ? "text-dim" : ""}>
              <div className="flex items-baseline gap-2 font-mono text-[11px] text-faint">
                <span>{timeAgo(n.ts)}</span><span>{n.kind}</span>{n.held_for_quiet ? <span>held</span> : null}
                {!n.seen && (
                  <span className="ml-auto flex gap-2">
                    <button className="hover:text-glow" title={`This was useful: ${NAME} learns which notices you act on`} onClick={() => feedback(n, "acted")}>useful</button>
                    <button className="hover:text-bad" title={`Not useful: ${NAME} learns which notices you dismiss`} onClick={() => feedback(n, "dismissed")}>dismiss</button>
                  </span>
                )}
              </div>
              <p className="mt-0.5 line-clamp-2 text-[13.5px] leading-snug" title={n.text}>{n.text}</p>
            </li>
          ))}
        </ul>
        {(hidden > 0 || all) && list.length > 6 && (
          <button className="mt-2 text-[12px] text-faint hover:text-text" onClick={() => setAll(!all)}>{all ? "Less" : `More (${hidden})`}</button>
        )}
      </div>
      <div className="deck-card p-4">
        <button className="deck-eyebrow hover:text-text" aria-expanded={live} onClick={() => setLive(!live)}>Live events {live ? "▾" : "▸"}</button>
        {live && (
          <ul className="mt-2 max-h-96 space-y-0.5 overflow-y-auto font-mono text-xs">
            {basil.events.filter((e) => !/^brain\.(text|thinking)$/.test(e.topic)).map((e, i) => (
              <li key={`${e.id ?? i}-${e.ts}`} className="truncate">
                <span className="text-glow">{e.topic}</span> <span className="text-dim">{JSON.stringify(e.data).slice(0, 160)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
