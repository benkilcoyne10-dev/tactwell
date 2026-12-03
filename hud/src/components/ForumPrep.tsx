import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Q = { question: string; issue: string; why: string; rising: boolean; quote: string; who: string; practiced: number };
type Notes = { seconds: number; timed: boolean; verdict: "tight" | "over" | "long" | "short"; tips: string[]; tighter: string;
  saved_words: number; history: { line: string } };

const VERDICT: Record<Notes["verdict"], string> = { tight: "Inside the minute", over: "Over the minute", long: "Too long", short: "Short" };

/** Forum practice: the likely question (ranked from the user's voter talks), a stopwatch, his answer typed or dictated,
 *  and coach's notes worked out in code: time against the minute, filler, hedges, a tighter version. */
export default function ForumPrep({ version }: { version: number }) {
  const { data, reload } = useData<{ questions: Q[]; history: { count: number; line: string } }>("/api/forumprep", version);
  const [at, setAt] = useState(0);
  const [answer, setAnswer] = useState("");
  const [started, setStarted] = useState<number | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [notes, setNotes] = useState<Notes | null>(null);
  const [busy, setBusy] = useState(false);
  const tick = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearInterval(tick.current), []);
  if (!data?.questions.length) return null;
  const q = data.questions[at % data.questions.length];
  const start = () => {
    const t0 = Date.now();
    setStarted(t0); setElapsed(0); setNotes(null);
    window.clearInterval(tick.current);
    tick.current = window.setInterval(() => setElapsed(Math.round((Date.now() - t0) / 1000)), 500);
  };
  const submit = async () => {
    window.clearInterval(tick.current);
    const seconds = started ? (Date.now() - started) / 1000 : undefined;
    setBusy(true);
    try {
      setNotes(await post<Notes>("/api/forumprep/answer", { question: q.question, issue: q.issue, answer, seconds }));
      setStarted(null);
      void reload();
    } catch (e) { toast((e as Error).message || "Couldn't check that answer", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const next = () => { window.clearInterval(tick.current); setAt((n) => n + 1); setAnswer(""); setNotes(null); setStarted(null); };
  return (
    <div className="border-t border-edge pt-4" aria-label="Forum practice">
      <div className="flex items-baseline justify-between gap-3">
        <div className="text-[10.5px] uppercase tracking-[0.14em] text-faint">Forum practice</div>
        <button className="text-[11.5px] text-faint hover:text-text" onClick={next}>Next question</button>
      </div>
      <p className="mt-1.5 text-[14.5px] leading-snug text-text">{q.question}</p>
      <p className="mt-0.5 text-[11.5px] text-dim">
        <span className={q.rising ? "text-glow" : ""}>{q.why}</span>
        {q.quote && <span className="text-faint"> · "{q.quote}"{q.who ? `, ${q.who}` : ""}</span>}
      </p>
      <textarea className="mt-2 w-full rounded-lg border border-edge bg-raised p-2.5 text-[13px] text-text" rows={4}
        value={answer} onChange={(e) => { setAnswer(e.target.value); if (started === null && !notes) start(); }}
        placeholder="Start the clock and answer out loud, or dictate here" aria-label="Your answer" />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {started === null
          ? <button className="btn" onClick={start}>Start the clock</button>
          : <span className={`font-mono text-[13px] tabular-nums ${elapsed > 60 ? "text-warn" : "text-text"}`} aria-live="off">
              {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}
            </span>}
        <button className="btn btn-primary" disabled={busy || answer.trim().split(/\s+/).length < 3} onClick={() => void submit()}>
          Check my answer
        </button>
      </div>
      {notes && (
        <div className="mt-3 rounded-lg bg-raised px-3 py-2.5 animate-rise">
          <div className={`text-[13px] font-medium ${notes.verdict === "tight" ? "text-glow" : "text-warn"}`}>
            {VERDICT[notes.verdict]} · {notes.timed ? "" : "about "}{Math.round(notes.seconds)} s
          </div>
          {notes.tips.length > 0 && (
            <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[12.5px] text-dim">{notes.tips.map((t) => <li key={t}>{t}</li>)}</ul>
          )}
          {notes.tighter && (
            <p className="mt-2 text-[12.5px] leading-snug text-text">
              <span className="text-[10.5px] uppercase tracking-[0.14em] text-faint">Tighter ({notes.saved_words} words cut) </span>{notes.tighter}
            </p>
          )}
        </div>
      )}
      <p className="mt-2 text-[11px] text-faint">{notes?.history.line ?? data.history.line} Or say "{NAME}, forum prep" to drill by voice.</p>
    </div>
  );
}
