import { useState } from "react";
import { eventTitle } from "../lib";
import Icon from "./Icon";
import { useData } from "./useData";

const HEAD = "mb-1 text-[11px] uppercase tracking-wide text-faint"; // the three section heads, written once

type Prep = {
  threads: { from: string; subject: string; gist: string; msg_id: string }[];
  loops: { id: number; what: string; who: string; direction: string; due: string }[];
  decisions: { id: number; what: string; why: string; day: string }[];
  memories: string[]; notes: string; where: string;
};
type Meeting = { id: string; title: string; starts: string; in_min: number; who: string[]; prep: Prep };

/** Within an hour of a meeting with someone: "Next up" with a Prep button that opens what the user's own mail, loops,
 *  decisions and notes say about them. Nothing for a dentist, nothing from the demo calendar. */
export default function MeetingPrepCard({ version }: { version: number }) {
  const meetings = useData<{ events: Meeting[] }>("/api/meeting/prep", version, 5 * 60000).data?.events ?? [];
  const [open, setOpen] = useState<string | null>(null);
  if (!meetings.length) return null;
  return (
    <>
      {meetings.slice(0, 2).map((m) => {
        const p = m.prep;
        const empty = !p.threads.length && !p.loops.length && !p.decisions.length && !p.memories.length && !p.notes;
        return (
          <section key={m.id} className="deck-card p-4" aria-label={`Next up: ${eventTitle(m.title)}`}>
            <div className="flex items-center gap-2">
              <span className="deck-eyebrow">Next up</span>
              <span className="ml-auto text-[12px] text-faint">{m.starts} · {m.in_min ? `in ${m.in_min} min` : "now"}</span>
            </div>
            <div className="mt-1.5 flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <p className="text-[15px] font-medium leading-snug">{eventTitle(m.title)}</p>
                <p className="mt-0.5 text-[12px] text-dim">With {m.who.join(", ")}</p>
              </div>
              <button className="btn shrink-0 px-3 py-1.5 text-[12px]" aria-expanded={open === m.id}
                onClick={() => setOpen(open === m.id ? null : m.id)}>{open === m.id ? "Close" : "Prep"}</button>
            </div>
            {open === m.id && (
              <div className="mt-3 space-y-3 border-t border-white/[0.06] pt-3 text-[12.5px] leading-snug animate-rise">
                {empty && <p className="text-faint">Nothing in your mail, loops or notes about them yet.</p>}
                {p.threads.length > 0 && (
                  <div>
                    <p className={HEAD}>Last emails</p>
                    <ul className="space-y-1.5">
                      {p.threads.map((t) => (
                        <li key={t.msg_id}><span className="text-text">{t.from}</span> · {t.subject}
                          {t.gist && <span className="block text-dim">{t.gist}</span>}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {p.loops.length > 0 && (
                  <div>
                    <p className={HEAD}>Open loops</p>
                    <ul className="space-y-1">
                      {p.loops.map((l) => <li key={l.id}>{l.direction === "owed_to_me" ? "They owe you: " : "You owe: "}{l.what}</li>)}
                    </ul>
                  </div>
                )}
                {(p.decisions.length > 0 || p.memories.length > 0) && (
                  <div>
                    <p className={HEAD}>What you've decided and noted</p>
                    <ul className="space-y-1 text-dim">
                      {p.decisions.map((d) => <li key={d.id}><Icon name="tasks" size={11} className="mr-1 inline" />{d.what}</li>)}
                      {p.memories.map((t, i) => <li key={i}>{t}</li>)}
                    </ul>
                  </div>
                )}
                {(p.notes || p.where) && (
                  <p className="text-dim">{p.where && <span className="text-text">{p.where}. </span>}{p.notes}</p>
                )}
              </div>
            )}
          </section>
        );
      })}
    </>
  );
}
