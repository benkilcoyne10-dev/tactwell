import { NAME } from "../brand";
import { useState } from "react";
import { del, post } from "../api";
import { useAction, useData } from "./useData";

type Term = { term: string; meaning: string; say: string; status: string; seen_in: string };

/** The user's own acronyms and names: what they mean and how Basil should say them. New ones from his mail or
 *  task board show up once as questions; "Skip" means Basil never asks about that one again. */
export default function GlossaryCard({ version }: { version: number }) {
  const data = useData<{ terms: Term[]; questions: Term[] }>("/api/glossary", version);
  const act = useAction();
  const [draft, setDraft] = useState({ term: "", meaning: "", say: "" });
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const terms = data.data?.terms ?? [];
  const questions = data.data?.questions ?? [];
  const save = (term: string, meaning: string, say = "") =>
    void act.run(() => post("/api/glossary", { term, meaning, say: say || undefined }).then(() => data.reload()));
  const drop = (term: string, skip = false) =>
    void act.run(() => del(`/api/glossary/${encodeURIComponent(term)}${skip ? "?skip=1" : ""}`).then(() => data.reload()));

  return (
    <div className="panel">
      <span className="label">Your terms</span>
      <p className="mt-1 text-xs text-dim">Acronyms and names {NAME} uses your way, in summaries and out loud.</p>
      {questions.length > 0 && (
        <ul className="mt-2 space-y-2 text-sm">
          {questions.slice(0, 3).map((q) => (
            <li key={q.term} className="rounded-lg border border-edge p-2">
              <div className="text-xs text-dim">Seen in {q.seen_in || "your mail"}: what does <span className="text-text">{q.term}</span> stand for?</div>
              <div className="mt-1.5 flex gap-2">
                <input className="input flex-1" value={answers[q.term] ?? ""} placeholder="Meaning"
                  onChange={(e) => setAnswers({ ...answers, [q.term]: e.target.value })} aria-label={`Meaning of ${q.term}`} />
                <button className="btn-primary" disabled={!answers[q.term]?.trim()} onClick={() => save(q.term, answers[q.term])}>Save</button>
                <button className="btn-ghost text-xs" onClick={() => drop(q.term, true)}>Skip</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <ul className="mt-2 space-y-1 text-sm">
        {terms.map((t) => (
          <li key={t.term} className="flex items-start gap-2">
            <span className="chip shrink-0">{t.term}</span>
            <span className="min-w-0 flex-1">{t.meaning || <span className="text-faint">no meaning yet</span>}
              {t.say && <span className="block text-xs text-dim">said "{t.say}"</span>}</span>
            <button className="btn-ghost text-xs" onClick={() => drop(t.term)} aria-label={`Remove ${t.term}`}>Remove</button>
          </li>
        ))}
      </ul>
      <form className="mt-2 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); save(draft.term, draft.meaning, draft.say); setDraft({ term: "", meaning: "", say: "" }); }}>
        <input className="input w-20" value={draft.term} placeholder="PTO" maxLength={10} aria-label="Term"
          onChange={(e) => setDraft({ ...draft, term: e.target.value.toUpperCase() })} />
        <input className="input min-w-0 flex-1" value={draft.meaning} placeholder="What it means" aria-label="Meaning"
          onChange={(e) => setDraft({ ...draft, meaning: e.target.value })} />
        <input className="input w-28" value={draft.say} placeholder="Say it (optional)" aria-label="Pronunciation"
          onChange={(e) => setDraft({ ...draft, say: e.target.value })} />
        <button className="btn" disabled={!draft.term.trim() || (!draft.meaning.trim() && !draft.say.trim())}>Add</button>
      </form>
      {act.error && <p className="mt-2 text-xs text-warn">{act.error}</p>}
    </div>
  );
}
