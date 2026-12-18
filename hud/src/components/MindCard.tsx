import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import Sheet from "./Sheet";
import { Card, TileHead } from "./Tile";
import { useData } from "./useData";
import CountUp from "./CountUp";

type Q = { id: string; question: string; why: string; branch: string; priority: number; status: string; answer: string };
type Mind = {
  question: Q | null; open: Q[]; answered: Q[]; lessons: { lesson: string; evidence: string }[];
  journal: { date: string; text: string }[]; last_reflection: string | null;
};

/** Every journal entry Basil has kept, newest first. */
function Journal({ onClose }: { onClose: () => void }) {
  const { data, error } = useData<{ entries: { date: string; text: string }[] }>("/api/mind/journal", 0);
  return (
    <Sheet open onClose={onClose} title={`${NAME}'s journal`}>
      {!data && <p className="text-sm text-faint">{error || "Opening…"}</p>}
      {data?.entries.map((e, i) => (
        <article key={i} className="mb-5">
          <h4 className="text-[12.5px] font-semibold text-faint">{new Date(e.date + "T12:00").toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</h4>
          <p className="mt-1 text-[15px] leading-relaxed">{e.text}</p>
        </article>
      ))}
    </Sheet>
  );
}

/** Basil's curious mind: one question a day, what it learned, and its notes to itself. */
export default function MindCard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Mind>("/api/mind", basil.version);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [shown, setShown] = useState(""); // which count is opened into its list
  const [reading, setReading] = useState(false); // the journal pages
  if (!data) return null;
  const q = data.question;
  const last = data.journal[data.journal.length - 1];
  const counts = [
    { key: "open", label: "wondering", rows: data.open.map((o) => o.question) },
    { key: "lessons", label: "notes to self", rows: data.lessons.map((l) => l.lesson) },
    { key: "answered", label: "you told me", rows: data.answered.map((a) => a.answer) },
  ];

  const act = async (what: string, fn: () => Promise<unknown>) => {
    setBusy(what); setErr("");
    try { await fn(); setAnswer(""); await reload(); } catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  };

  return (
    <Card className="p-5" glow={!!q}>
      <TileHead icon="spark" hue="violet" title={q ? `${NAME} has a question` : "Learning"}>
        <span className="hidden text-[11px] text-faint sm:inline">
          {data.last_reflection ? `reflected ${new Date(data.last_reflection).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}` : "hasn't reflected yet"}
        </span>
        <button className="btn-ghost px-2 py-1 text-xs" disabled={!!busy} title="Reflect now: grow the mind map and think of questions"
          onClick={() => act("reflect", () => post("/api/mind/reflect"))}>
          <Icon name="spark" size={13} className={busy === "reflect" ? "animate-spin" : ""} />
          {busy === "reflect" ? "Thinking…" : "Reflect"}
        </button>
      </TileHead>

      {q ? (
        <div className="mt-3">
          <p className="deck-display text-[19px] leading-snug">{q.question}</p>
          {q.why && <p className="mt-1 line-clamp-2 text-[12px] text-faint" title={q.why}>Why I'm asking: {q.why}</p>}
          <div className="mt-3 flex gap-2">
            <input aria-label={`Tell ${NAME}`} className="input" placeholder={`Tell ${NAME}…`} value={answer} onChange={(e) => setAnswer(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && answer.trim()) void act("answer", () => post(`/api/mind/questions/${q.id}`, { answer })); }} />
            <button className="btn-primary shrink-0 px-4" disabled={!answer.trim() || !!busy}
              onClick={() => act("answer", () => post(`/api/mind/questions/${q.id}`, { answer }))}>Answer</button>
          </div>
          <button className="mt-2 text-[11.5px] text-faint hover:text-text" disabled={!!busy}
            onClick={() => act("skip", () => post(`/api/mind/questions/${q.id}`, { skip: true }))}>Not now</button>
        </div>
      ) : (
        <p className="mt-3 text-sm text-dim">No open questions. Tap Reflect and {NAME} will look for gaps in what it knows.</p>
      )}
      {err && <p className="mt-2 text-xs text-bad">{err}</p>}

      {/* counts first; a tap opens the one list */}
      <div className="mt-4 grid grid-cols-3 gap-2">
        {counts.map((c) => (
          <button key={c.key} disabled={!c.rows.length} aria-expanded={shown === c.key} onClick={() => setShown(shown === c.key ? "" : c.key)}
            className={`press rounded-xl p-3 text-left ${shown === c.key ? "bg-selected" : "bg-raised"}`}>
            <span className="num block text-[26px] leading-none"><CountUp value={c.rows.length} /></span>
            <span className={`mt-1 block text-[12px] ${shown === c.key ? "text-text" : "text-faint"}`}>{c.label}</span>
          </button>
        ))}
      </div>
      {shown && (
        <ul className="mt-2 flex animate-rise flex-col gap-1.5 text-[12.5px] text-dim">
          {counts.find((c) => c.key === shown)!.rows.map((row, i) => <li key={i} className="rounded-lg bg-raised px-3 py-2">{row}</li>)}
        </ul>
      )}

      {last && (
        <button className="mt-3 block w-full text-left" aria-haspopup="dialog" onClick={() => setReading(true)}>
          <span className="block text-[12.5px] font-semibold text-faint">{NAME}'s journal · {last.date}</span>
          <span className="mt-1 line-clamp-3 text-[13px] leading-relaxed text-dim">{last.text}</span>
          <span className="text-xs text-glow">Read the journal</span>
        </button>
      )}
      {reading && <Journal onClose={() => setReading(false)} />}
    </Card>
  );
}
