import { NAME } from "../brand";
import { useState } from "react";
import { del, patch, post } from "../api";
import { forgetAsk } from "../reviewActions";
import type { Basil } from "../useBasil";
import { EMPTY, useWit } from "../voice";
import { useAction, useData } from "./useData";
import DossierCard from "./DossierCard";
import GlossaryCard from "./GlossaryCard";
import WhatIKeep from "./WhatIKeep";
import CaptainsLog from "./CaptainsLog";
import LetterCard from "./LetterCard";
import { useFlags } from "./FlagSwitch";
import { Card, TileHead } from "./Tile";

type Memory = { id: number; kind: string; content: string; tags: string[]; importance: number; provenance: string; status: string; evidence: string; updated_at: string };
type Insight = { key: string; kind: string; text: string; evidence: string; confidence: number; status: "proposed" | "confirmed" | "rejected"; first_seen: string };

/** Patterns Basil found in the user's real data. Proposed ones change nothing until he says yes. */
function Noticed({ version }: { version: number }) {
  const data = useData<{ insights: Insight[] }>("/api/insights", version);
  const wit = useWit(version);
  const act = useAction();
  const items = (data.data?.insights ?? []).filter((i) => i.status !== "rejected");
  const answer = (key: string, a: "yes" | "no" | "forget") =>
    void act.run(() => post(`/api/insights/${encodeURIComponent(key)}/answer`, { answer: a }).then(() => data.reload()));
  return (
    <Card className="p-4">
      <TileHead icon="spark" hue="violet" title="What I've noticed" />
      <p className="mt-2 text-xs text-dim">From your real data only. Nothing here shapes timing or the briefing until you say yes.</p>
      <ul className="mt-2 space-y-2 text-sm">
        {items.length === 0 && <li className="text-dim">{EMPTY.noticed(wit)}</li>}
        {items.map((i) => (
          <li key={i.key} className="rounded-lg border border-edge p-2">
            <div className="flex items-start gap-2">
              <span className="flex-1">{i.text}</span>
              <span className={`chip ${i.status === "confirmed" ? "chip-glow" : ""}`}>{i.status === "confirmed" ? "in use" : "guess"}</span>
            </div>
            <div className="mt-1 text-xs text-dim">{i.evidence} · {Math.round(i.confidence * 100)}% sure · since {i.first_seen}</div>
            <div className="mt-2 flex flex-wrap gap-2">
              {i.status === "proposed" && <button className="btn-primary" onClick={() => answer(i.key, "yes")}>Yes</button>}
              {i.status === "proposed" && <button className="btn" onClick={() => answer(i.key, "no")}>No</button>}
              <button className="btn-ghost text-xs" onClick={() => answer(i.key, "forget")}>Forget</button>
            </div>
          </li>
        ))}
      </ul>
      {act.error && <p className="mt-2 text-xs text-warn">{act.error}</p>}
    </Card>
  );
}

/** The answers to one thing Basil is checking: yes, no, or the right version in your words. */
function Answers({ id, no, done }: { id: number; no: string; done: () => void }) {
  const [fixing, setFixing] = useState(false);
  const [words, setWords] = useState("");
  const act = useAction();
  const send = (body: { answer: string; correction?: string }) =>
    void act.run(() => post(`/api/memories/${id}/answer`, body).then(done));
  return (
    <>
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="btn-primary" onClick={() => send({ answer: "yes" })}>Yes</button>
        <button className="btn" onClick={() => send({ answer: "no" })}>{no}</button>
        {!fixing && <button className="btn-ghost" onClick={() => setFixing(true)}>Correct it</button>}
      </div>
      {fixing && (
        <div className="mt-2 flex gap-2">
          <input aria-label="Correct it in your words" className="input flex-1" placeholder="In your words" value={words} onChange={(e) => setWords(e.target.value)} />
          <button className="btn" disabled={!words.trim()} onClick={() => send({ answer: "correct", correction: words })}>Save</button>
        </div>
      )}
      {act.error && <p className="mt-2 text-xs text-warn">{act.error}</p>}
    </>
  );
}

/** What Basil knows: your rules, stated facts, and guesses waiting for your yes or no. */
export default function MemoryPanel({ basil }: { basil: Basil }) {
  const all = useData<Memory[]>("/api/memories?limit=500", basil.version);
  const [draft, setDraft] = useState("");
  const [kind, setKind] = useState("fact");
  const [forget, setForget] = useState("");
  const [filter, setFilter] = useState("");
  const review = useData<Pick<Memory, "id" | "content">[]>("/api/memories/review", basil.version);
  const [sel, setSel] = useState(0);
  const [more, setMore] = useState(false);
  const [tools, setTools] = useState(false);
  const [edit, setEdit] = useState<{ id: number; words: string } | null>(null);
  const act = useAction();
  const rows = (all.data ?? []).filter((m) => m.kind !== "episode_summary" && (!filter || m.content.toLowerCase().includes(filter.toLowerCase())));
  const proposals = rows.filter((m) => m.status === "proposed" && !m.tags.includes("insight"));
  const rules = rows.filter((m) => m.kind === "rule" && m.status === "active");
  const facts = rows.filter((m) => m.kind !== "rule" && m.status === "active" && !m.tags.includes("insight"));
  const done = () => { void all.reload(); void review.reload(); };
  const flags = useFlags(basil.version);
  const g = proposals[0];
  const check = g ? undefined : review.data?.[0]; // one question at a time: new guesses first
  const shown = more || filter ? facts : facts.slice(0, 8);

  return (
    <div className="space-y-3">
      <DossierCard />
      {flags.on("23-monthly-letter-from-basil") && <LetterCard version={basil.version} />}
      {flags.on("23-captain-s-log") && <CaptainsLog version={basil.version} />}
      <Noticed version={basil.version} />
      <GlossaryCard version={basil.version} />
      {g && (
        <Card glow className="p-4">
          <TileHead icon="spark" hue="sky" title="Is this right?"><span className="chip">1 of {proposals.length}</span></TileHead>
          <p className="mt-2 text-[15px]">{g.content}</p>
          {g.evidence && <p className="mt-1 line-clamp-2 text-xs text-dim">Seen: {g.evidence}</p>}
          <Answers key={g.id} id={g.id} no="No" done={done} />
          <p className="mt-2 text-xs text-faint">These don't change anything until you say yes.</p>
        </Card>
      )}
      {check && (
        <Card className="p-4">
          <TileHead icon="memory" hue="sky" title="Still true?"><span className="chip">{review.data!.length} this week</span></TileHead>
          <p className="mt-2 text-[15px]">{check.content}</p>
          <Answers key={check.id} id={check.id} no="Not anymore" done={done} />
        </Card>
      )}

      <Card className="p-4">
        <TileHead icon="shield" hue="rose" title="Your rules"><span className="num text-[22px]">{rules.length}</span></TileHead>
        <ul className="mt-2 space-y-1 text-sm">
          {rules.length === 0 && <li className="text-dim">None yet. Tell {NAME} “never…” or “from now on…” and it keeps your words here.</li>}
          {rules.map((m) => (
            <li key={m.id} className="flex items-start gap-2">
              <span className="flex-1">“{m.content}”</span>
              <button className="text-xs text-dim hover:text-bad" onClick={() => window.confirm(`Remove this rule?\n\n${m.content}`) && void act.run(() => del(`/api/memories/${m.id}`).then(done))}>remove</button>
            </li>
          ))}
        </ul>
      </Card>

      <Card className="p-4">
        <TileHead icon="memory" hue="violet" title="What I know about you"><span className="num text-[22px]">{facts.length}</span></TileHead>
        <p className="mt-2 text-xs text-dim">Kept on this computer and nowhere else. Open one to edit it or have it forgotten.</p>
        <input aria-label="Filter" className="input mt-2" placeholder="Filter" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <ul className="mt-2 text-sm">
          {shown.map((m) => (
            <li key={m.id} className="border-b border-edge py-1.5 last:border-0">
              <button className="flex w-full items-start gap-2 text-left" aria-expanded={sel === m.id} onClick={() => setSel(sel === m.id ? 0 : m.id)}>
                <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${m.provenance === "stated" ? "bg-faint" : "bg-glow"}`} />
                <span className={`flex-1 ${sel === m.id ? "" : "line-clamp-2"}`}>{m.content}</span>
              </button>
              {sel === m.id && (
                <div className="mt-1 flex items-center gap-2 pl-3.5 text-xs text-dim">
                  <span>{m.provenance} {m.kind}</span>
                  <button className="ml-auto hover:text-text" onClick={() => setEdit({ id: m.id, words: m.content })}>Edit</button>
                  <button className="hover:text-bad" onClick={() => window.confirm(`Forget this?\n\n${m.content}`) && void act.run(() => del(`/api/memories/${m.id}`).then(done))}>Forget</button>
                </div>
              )}
              {sel === m.id && edit?.id === m.id && (
                <form className="mt-2 flex gap-2 pl-3.5" onSubmit={(e) => {
                  e.preventDefault();
                  void act.run(() => patch(`/api/memories/${m.id}`, { content: edit.words }).then(() => { setEdit(null); done(); }));
                }}>
                  <input aria-label="Edit this memory" className="input flex-1" value={edit.words} onChange={(e) => setEdit({ id: m.id, words: e.target.value })} />
                  <button className="btn" disabled={!edit.words.trim() || edit.words.trim() === m.content}>Save</button>
                  <button type="button" className="btn-ghost" onClick={() => setEdit(null)}>Cancel</button>
                </form>
              )}
            </li>
          ))}
        </ul>
        {facts.length > shown.length && <button className="btn-ghost mt-1 text-xs" onClick={() => setMore(true)}>More ({facts.length - shown.length})</button>}
        <button className="btn-ghost mt-1 text-xs" aria-expanded={tools} onClick={() => setTools(!tools)}>{tools ? "Done" : "Add or forget"}</button>
        {tools && <>
        <form
          className="mt-3 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run(() => post("/api/memories", { content: draft, kind }).then(() => { setDraft(""); done(); }));
          }}
        >
          <select aria-label="Kind of memory" className="input w-32" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="fact">fact</option>
            <option value="preference">preference</option>
            <option value="rule">rule</option>
            <option value="note">note</option>
          </select>
          <input aria-label={`Something ${NAME} should know`} className="input" placeholder={`Something ${NAME} should know`} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <button className="btn-primary" disabled={!draft.trim()}>Add</button>
        </form>
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            // the button's own length rule, checked here too: Enter must not ask about one letter
            if (forget.trim().length < 2 || !window.confirm(forgetAsk(forget, (all.data ?? []).filter((m) => m.kind !== "episode_summary").map((m) => m.content)))) return;
            void act.run(() => post<{ deleted: number }>("/api/forget", { what: forget }).then((r) => { setForget(""); act.setError(`Forgot ${r.deleted} item(s).`); done(); }));
          }}
        >
          <input aria-label="Forget everything about" className="input" placeholder="Forget everything about…" value={forget} onChange={(e) => setForget(e.target.value)} />
          <button className="btn-danger" disabled={forget.trim().length < 2}>Forget</button>
        </form>
        </>}
        {act.error && <p className="mt-2 text-xs text-warn">{act.error}</p>}
      </Card>
      {flags.on("21-what-i-keep") && <WhatIKeep version={basil.version} />}
    </div>
  );
}
