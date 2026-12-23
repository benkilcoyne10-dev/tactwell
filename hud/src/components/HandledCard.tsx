import { useState } from "react";
import { post } from "../api";
import { eventTitle } from "../lib";
import { useData } from "./useData";

type Item = { id: number; kind: string; title: string; link: string; body: string; left: string; copy: boolean };
type View = { items: Item[]; more: number; own: { text: string; undo_id?: number }[] };

/** "Handled for you": work finished before the user asked. The first one carries the single thing left for them; the
 *  rest wait as one line each. Nothing here was sent. Hidden when there is nothing to show. A phone's first screen
 *  has its own list of what Tactwell did by itself (PhoneHome), so there `own` is off and only finished work shows. */
export default function HandledCard({ version, own = true }: { version: number; own?: boolean }) {
  const { data, reload } = useData<View>("/api/handled", version, 5 * 60000);
  const [picked, setPicked] = useState<number | null>(null);
  const mine = own && data ? data.own : [];
  if (!data || !(data.items.length || mine.length)) return null;
  const first = data.items.find((i) => i.id === picked) ?? data.items[0];
  const act = (path: string, body: object) => void post(path, body).catch(() => undefined).then(reload);
  return (
    <section className="deck-card p-4 sm:p-5" aria-label="Handled for you">
      <div className="deck-eyebrow">Handled for you</div>
      {first && (
        <div key={first.id} className="mt-2 animate-rise">
          <p className="text-[17px] font-medium leading-snug">{eventTitle(first.title)}</p>
          {first.body && <p className={`mt-2 whitespace-pre-line text-[13px] leading-relaxed text-dim ${first.link ? "line-clamp-6" : ""}`}>{first.body.replace(/\n\n+/g, "\n")}</p>}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {first.link && <a className="btn btn-primary" href={first.link} target="_blank" rel="noreferrer"
              onClick={() => { if (first.copy) void navigator.clipboard?.writeText(first.body).catch(() => undefined); }}>{first.copy ? "Copy it and open Gmail" : first.left}</a>}
            <button className="btn" onClick={() => act(`/api/handled/${first.id}/done`, {})}>{first.link ? "Done" : "Got it"}</button>
          </div>
        </div>
      )}
      <ul className="mt-3 space-y-1 text-[13px] empty:hidden">
        {data.items.filter((i) => i !== first).map((i) => (
          <li key={i.id}><button className="w-full py-1.5 text-left text-dim hover:text-text" onClick={() => setPicked(i.id)}>{eventTitle(i.title)}</button></li>
        ))}
        {mine.map((o) => (
          <li key={o.text} className="flex items-baseline gap-3 py-1 text-faint">
            <span className="min-w-0 flex-1">{o.text}</span>
            {o.undo_id != null && <button className="hover:text-text" onClick={() => act("/api/undo", { id: o.undo_id })}>Undo</button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
