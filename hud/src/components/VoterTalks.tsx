import { useState } from "react";
import { api, post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Talk = { id: number; day: string; who: string; place: string; note: string; issues: string[]; follow_up: number };
type Issue = { issue: string; count: number; recent: number; rising: boolean; share: number;
  quotes: { id: number; day: string; who: string; text: string }[]; places: string[] };
export type VoterBriefT = { total: number; recent: number; issues: Issue[]; untagged: number; line: string;
  follow_ups: { id: number; who: string; day: string; days: number; late: boolean; text: string }[]; talks: Talk[] };

export function useVoterBrief(version: number) {
  return useData<VoterBriefT>("/api/voter-talks", version);
}

/** Voter conversations: jot what someone said, and the top-issues brief builds itself (ranked, what's rising,
 * call-backs owed). Tap an issue to see the notes behind it. */
export default function VoterTalks({ version }: { version: number }) {
  const { data, reload } = useVoterBrief(version);
  const [note, setNote] = useState("");
  const [who, setWho] = useState("");
  const [place, setPlace] = useState("");
  const [follow, setFollow] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const filtered = useData<VoterBriefT>(focus ? `/api/voter-talks?issue=${encodeURIComponent(focus)}` : "/api/voter-talks", version);
  if (!data) return null;
  const act = async (path: string, body: unknown, ok?: string) => {
    try {
      const out = await post<VoterBriefT>(path, body);
      if (ok) toast(ok, { tone: "done", icon: "tasks" });
      await reload(); if (focus) await filtered.reload();
      return out;
    } catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); return null; }
  };
  const add = async () => {
    if (note.trim().length < 3) return;
    const out = await act("/api/voter-talks", { note, who, place, follow_up: follow });
    if (out) {
      const tags = out.talks[0]?.issues ?? [];
      toast(tags.length ? `Logged · ${tags.join(", ")}` : "Logged (no issue spotted; tag it in chat)", { tone: "done", icon: "tasks" });
      setNote(""); setWho(""); setFollow(false);
    }
  };
  const copy = async () => {
    try {
      const { markdown } = await api<{ markdown: string }>("/api/voter-talks/brief.md");
      await navigator.clipboard.writeText(markdown);
      toast("Top-issues brief copied", { tone: "done", icon: "tasks" });
    } catch { toast("Couldn't copy the brief", { tone: "warn" }); }
  };
  const max = Math.max(1, ...data.issues.map((i) => i.count));
  const shown = focus ? (filtered.data?.talks ?? []) : data.talks.slice(0, 4);
  return (
    <div className="mt-2 rounded-xl border border-edge bg-ink/40 p-3">
      {data.line && <p className="mb-2 text-[12.5px] leading-snug text-dim">{data.line}.</p>}
      {data.issues.length > 0 && (
        <ul className="space-y-1">
          {data.issues.slice(0, 6).map((i) => (
            <li key={i.issue}>
              <button className={`flex w-full items-center gap-2 text-left text-[12.5px] ${focus === i.issue ? "text-glow" : "hover:text-text"}`}
                aria-pressed={focus === i.issue} onClick={() => setFocus((f) => (f === i.issue ? null : i.issue))}
                title={i.quotes[0] ? `"${i.quotes[0].text}"` : i.issue}>
                <span className="w-36 shrink-0 truncate">{i.issue}{i.rising && <span className="text-warn"> ↑</span>}</span>
                <span className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
                  <span className={`absolute inset-y-0 left-0 rounded-full ${i.rising ? "bg-warn" : "bg-glow"}`} style={{ width: `${Math.round((i.count / max) * 100)}%` }} />
                </span>
                <span className="w-6 shrink-0 text-right text-faint">{i.count}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {data.follow_ups.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-[12.5px]">
          {data.follow_ups.slice(0, 3).map((f) => (
            <li key={f.id} className="flex items-center gap-2">
              <span className={`min-w-0 flex-1 truncate ${f.late ? "text-warn" : "text-dim"}`} title={f.text}>Call back {f.who}{f.days > 0 ? ` · ${f.days} d` : ""}</span>
              <button className="shrink-0 text-[11px] text-faint hover:text-glow" onClick={() => void act(`/api/voter-talks/${f.id}`, { followed_up: true }, "Marked called back")}>done</button>
            </li>
          ))}
        </ul>
      )}
      {shown.length > 0 && (
        <ul className="mt-2 space-y-1 border-t border-edge pt-2 text-[12.5px]">
          {shown.map((t) => (
            <li key={t.id} className="flex gap-2">
              <span className="w-11 shrink-0 text-faint">{t.day.slice(5)}</span>
              <span className="min-w-0 flex-1 text-dim">
                {(t.who || t.place) && <span className="text-text">{[t.who, t.place].filter(Boolean).join(" · ")}: </span>}
                {t.note}
              </span>
              <button className="shrink-0 self-start text-[11px] text-faint hover:text-bad" title="Remove this note"
                onClick={() => void act(`/api/voter-talks/${t.id}/remove`, {})}>✕</button>
            </li>
          ))}
        </ul>
      )}
      <form className="mt-2.5 flex flex-col gap-1.5" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <textarea className="input min-h-[52px] resize-y" value={note} onChange={(e) => setNote(e.target.value)}
          placeholder="What did they care about?" aria-label="What the voter said" />
        {note.trim().length > 2 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <input className="input min-w-0 flex-1" value={who} onChange={(e) => setWho(e.target.value)} placeholder="Who (optional)" aria-label="Who" />
            <input className="input min-w-0 flex-1" value={place} onChange={(e) => setPlace(e.target.value)} placeholder="Where" aria-label="Where" />
            <button type="button" aria-pressed={follow} className={`chip py-0.5 text-[11px] ${follow ? "chip-glow" : ""}`}
              onClick={() => setFollow((f) => !f)}>call back</button>
          </div>
        )}
        <div className="flex gap-2">
          <button className="btn" type="submit" disabled={note.trim().length < 3}>Log talk</button>
          {data.total > 0 && <button type="button" className="chip ml-auto hover:text-text" onClick={() => void copy()}>copy brief</button>}
        </div>
      </form>
    </div>
  );
}
