import { NAME } from "../brand";
import { useState } from "react";
import { del, patch, post } from "../api";
import { runCheckin } from "../checkin";
import { buildIdea, tryIdea } from "../scout";
import type { Basil } from "../useBasil";
import BriefingCard from "./BriefingCard";
import InboxActions from "./InboxActions";
import WatchList from "./WatchList";
import Waiting from "./Waiting";
import ShoppingCard from "./ShoppingCard";
import Sections from "./Sections";
import { toast } from "./Toasts";
import { useAction, useData } from "./useData";
import Fresh from "./Fresh";
import CountUp from "./CountUp";
import { useGlide } from "../glide";
import { TileHead } from "./Tile";
import { draftEdit, loopTiles, sortLoops, taskTiles } from "../loops";

const TONE: Record<string, string> = { warn: "text-warn", bad: "text-bad", glow: "text-glow", faint: "text-faint" };

type Task = { id: number; title: string; state: string; note: string; question: string; default_answer: string; blocked_reason: string; next_action: string; due: string };
type Loop = { id: number; what: string; who: string; direction: string; due: string; status: string };

const STATE_LABEL: Record<string, string> = { waiting_on_you: "Waiting on you", blocked: "Blocked", working: "Working", done: "Done" };
const STATE_STYLE: Record<string, string> = { waiting_on_you: "border-warn", blocked: "border-bad", working: "border-edge", done: "border-edge opacity-60" };

/** Plain text with line breaks kept and http(s) links clickable. */
function NoteText({ text, className = "" }: { text: string; className?: string }) {
  const parts = text.split(/(https?:\/\/[^\s)]+)/g);
  return (
    <div className={`whitespace-pre-wrap break-words leading-relaxed ${className}`}>
      {parts.map((p, i) => /^https?:\/\//.test(p)
        ? <a key={i} href={p} target="_blank" rel="noopener noreferrer" className="text-glow underline decoration-glow/30 underline-offset-2 hover:decoration-glow">{p.replace(/^https?:\/\//, "")}</a>
        : <span key={i}>{p}</span>)}
    </div>
  );
}

type FollowUp = { loop_id: number; who: string; waited_days: number; to: string; subject: string; body: string; open_url: string };

/** A ready follow-up for someone who's gone quiet: Basil wrote it, the user sends it (nothing is sent from here). */
function FollowUpDraft({ d }: { d: FollowUp }) {
  const [body, setBody] = useState(() => draftEdit.text(d.loop_id, d.body));
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(body);
      draftEdit.copied(d.loop_id);
      toast("Draft copied", { tone: "done" });
    } catch {
      toast("Couldn't copy here. Select the text instead.", { tone: "alert" });
    }
  };
  return (
    <div className="mt-1.5 basis-full rounded-xl border border-edge bg-raised p-3 text-xs">
      <div className="text-dim">
        {d.to ? <>To <span className="text-text">{d.to}</span> · </> : null}
        <span className="text-text">{d.subject}</span> · quiet {d.waited_days} days
      </div>
      <textarea aria-label="Follow-up draft" className="input mt-2 min-h-[8rem] w-full font-[inherit] text-[13px] leading-relaxed" value={body}
        onChange={(e) => { setBody(e.target.value); draftEdit.keep(d.loop_id, e.target.value); }} />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <button className="btn-primary px-3 py-1.5 text-xs" onClick={() => void copy()}>Copy</button>
        {d.open_url && <a className="btn px-3 py-1.5 text-xs" href={d.open_url} target="_blank" rel="noopener noreferrer">Open thread</a>}
        <span className="text-faint">Reply in that thread and paste. {NAME} doesn't send it.</span>
      </div>
    </div>
  );
}

type Idea = { n: number; title: string; meta: string; url: string; body: string[] };

/** The scout's note is "1. Title (kind, effort)\n   url\n   summary\n   Why: …\n   Risks: …" per idea. */
function parseIdeas(note: string): { ideas: Idea[]; footer: string } {
  const blocks = note.split(/\n\s*\n/);
  const ideas: Idea[] = [];
  const rest: string[] = [];
  for (const block of blocks) {
    const lines = block.split("\n").map((l) => l.trim()).filter(Boolean);
    const head = lines[0]?.match(/^(\d+)\.\s+(.*?)(?:\s+\(([^)]*)\))?$/);
    if (!head) { rest.push(block.trim()); continue; }
    const url = lines.find((l) => /^https?:\/\//.test(l)) ?? "";
    ideas.push({ n: Number(head[1]), title: head[2], meta: head[3] ?? "", url, body: lines.slice(1).filter((l) => l !== url) });
  }
  return { ideas, footer: rest.join("\n\n") };
}

function ScoutIdeas({ note, onTry, onBuild }: { note: string; onTry: (n: number) => void; onBuild: (n: number) => void }) {
  const { ideas, footer } = parseIdeas(note);
  if (!ideas.length) return <NoteText text={note} className="mt-1 text-xs text-dim" />;
  return (
    <div className="mt-3 space-y-2">
      {ideas.map((idea) => (
        <div key={idea.n} className="rounded-xl border border-edge bg-raised p-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-glow/15 text-[11px] font-semibold text-glow">{idea.n}</span>
            <span className="font-medium">{idea.title}</span>
            {idea.meta && <span className="chip py-0.5 text-[11px]">{idea.meta}</span>}
            <button className="btn ml-auto py-1 text-xs" title="Plans it and saves the plan as a note. Installs nothing." onClick={() => onTry(idea.n)}>Try this</button>
            <button className="btn py-1 text-xs" title="Hands it to Claude Code. Nothing starts before your yes." onClick={() => onBuild(idea.n)}>Build it</button>
          </div>
          {idea.url && <NoteText text={idea.url} className="mt-1 text-xs" />}
          {idea.body.map((line, i) => (
            <p key={i} className={`mt-1 text-xs leading-relaxed ${line.startsWith("Risks:") ? "text-warn/90" : "text-dim"}`}>{line}</p>
          ))}
        </div>
      ))}
      {footer && <p className="text-xs text-faint">{footer}</p>}
    </div>
  );
}

/** The task board and the open loops: what you owe people and what they owe you. */
export default function Tasks({ basil }: { basil: Basil }) {
  const tasks = useData<{ tasks: Task[]; counts: Record<string, number> }>("/api/tasks?include_done=1", basil.version);
  const loops = useData<Loop[]>("/api/loops", basil.version);
  const follow = useData<{ drafts: FollowUp[] }>("/api/loops/followups", basil.version);
  const [drafting, setDrafting] = useState<number | null>(null);
  const [splitting, setSplitting] = useState<number | null>(null);
  const draftFor = new Map((follow.data?.drafts ?? []).map((d) => [d.loop_id, d]));
  const [title, setTitle] = useState("");
  const [loop, setLoop] = useState({ what: "", who: "", direction: "i_owe", due: "" });
  const inbox = useData<{ pending: unknown[] }>("/api/inbox", basil.version);
  const shopping = useData<{ shopping: string[]; lists?: Record<string, string[]> }>("/api/shopping", basil.version);
  const [showDone, setShowDone] = useState(false);
  const [adding, setAdding] = useState(false);
  const [allLoops, setAllLoops] = useState(false);
  const act = useAction();
  const taskRows = useGlide<HTMLDivElement>(), loopRows = useGlide<HTMLUListElement>();
  const done = () => {
    void tasks.reload();
    void loops.reload();
  };
  const all = tasks.data?.tasks ?? [];
  const open = all.filter((t) => t.state !== "done");
  const finished = all.filter((t) => t.state === "done");
  const shown = showDone ? [...open, ...finished] : open;
  const tTiles = taskTiles(tasks.data?.counts);
  const sorted = sortLoops(loops.data, new Map((follow.data?.drafts ?? []).map((d) => [d.loop_id, d.waited_days])));

  const board = (
    <div className="space-y-3">
      <div className="panel">
        <TileHead icon="tasks" hue="gray" title="Tasks"><Fresh at={tasks.updatedAt} error={tasks.error} /></TileHead>
        {tTiles.length > 0 && open.length > 0 && (
          <div className="mt-3 grid grid-cols-4 gap-2">
            {tTiles.map((t) => (
              <div key={t.key} className="rounded-xl bg-raised px-2.5 py-2">
                <div className={`num text-[22px] leading-none ${TONE[t.tone]}`}><CountUp value={t.n} /></div>
                <div className="mt-1 truncate text-[11px] text-faint">{t.word}</div>
              </div>
            ))}
          </div>
        )}
        <div ref={taskRows} className="mt-2 space-y-2">
          {open.length === 0 && <p className="text-sm text-dim">Nothing open. Add one below, or tell {NAME}.</p>}
          {shown.map((t) => (
            <div key={t.id} data-glide={t.id} className={`rounded-xl border p-3 text-sm ${STATE_STYLE[t.state] ?? "border-edge"}`}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{t.title}</span>
                <span className="text-xs text-dim">{STATE_LABEL[t.state] ?? t.state}</span>
                {t.due && <span className="text-xs text-dim">due {t.due}</span>}
                <span className="ml-auto flex gap-1">
                  {t.state !== "done" && (
                    <button className="btn" disabled={splitting === t.id} title={`${NAME} splits it into 3-6 small steps with times and saves them as the note`}
                      onClick={() => {
                        setSplitting(t.id);
                        void act.run(() => post("/api/smaller", { title: t.title, context: t.note, key: `task:${t.id}`, task_id: t.id })
                          .then(() => { toast("Made smaller: steps saved to the task", { tone: "done" }); done(); }))
                          .finally(() => setSplitting(null));
                      }}>
                      {splitting === t.id ? "Splitting…" : "Make it smaller"}
                    </button>
                  )}
                  {t.state !== "done" && <button className="btn" onClick={() => void act.run(() => patch(`/api/tasks/${t.id}`, { state: "done" }).then(done))}>Done</button>}
                  <button className="text-xs text-dim hover:text-bad" onClick={() => window.confirm(`Delete this task?\n\n${t.title}`) && void act.run(() => del(`/api/tasks/${t.id}`).then(done))}>delete</button>
                </span>
              </div>
              {t.next_action && <div className="text-xs">First step: {t.next_action}</div>}
              {t.state === "waiting_on_you" && (
                <div className="mt-1 text-xs">
                  {t.question} <span className="text-dim">(default: {t.default_answer})</span>
                  <button className="btn ml-2" onClick={() => basil.send(`About "${t.title}": ${t.default_answer}`)}>Go with the default</button>
                </div>
              )}
              {t.state === "blocked" && <div className="text-xs text-bad">{t.blocked_reason}</div>}
              {t.note && t.state !== "done" && (t.title.startsWith("GitHub scout")
                ? <ScoutIdeas note={t.note} onTry={(n) => basil.send(tryIdea(t.id, n))} onBuild={(n) => basil.send(buildIdea(t.id, n))} />
                : <NoteText text={t.note} className="mt-1 text-xs text-dim" />)}
            </div>
          ))}
          {finished.length > 0 && (
            <button className="text-xs text-faint hover:text-dim" onClick={() => setShowDone((v) => !v)}>
              {showDone ? "Hide finished" : `Show ${finished.length} finished`}
            </button>
          )}
        </div>
        <form
          className="mt-3 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run(() => post("/api/tasks", { title }).then(() => { setTitle(""); done(); }));
          }}
        >
          <input aria-label="New task" className="input" placeholder="New task" value={title} onChange={(e) => setTitle(e.target.value)} />
          <button className="btn-primary shrink-0" disabled={!title.trim()}>Add</button>
        </form>
      </div>

      <div className="panel">
        <TileHead icon="send" hue="sky" title="Open loops">
          <Fresh at={loops.updatedAt} error={loops.error} />
          <button className="btn px-3 py-1 text-xs" aria-expanded={adding} onClick={() => setAdding((v) => !v)}>{adding ? "Close" : "Add"}</button>
        </TileHead>
        {sorted.length > 0 && (
          <div className="mt-3 grid grid-cols-3 gap-2">
            {loopTiles(loops.data, draftFor.size).map((t) => (
              <div key={t.word} className="rounded-xl bg-raised px-2.5 py-2">
                <div className={`num text-[22px] leading-none ${TONE[t.tone]}`}><CountUp value={t.n} /></div>
                <div className="mt-1 truncate text-[11px] text-faint">{t.word}</div>
              </div>
            ))}
          </div>
        )}
        <ul ref={loopRows} className="mt-3 space-y-2 text-sm">
          {sorted.length === 0 && <li className="text-dim">Nothing open · say track it after a promise; sent mail that goes 3 days without a reply files itself.</li>}
          {(allLoops ? sorted : sorted.slice(0, 4)).map((l) => (
            // the words get their own full line: in one row with the chip and buttons, a phone squeezed them
            // to a few letters wide ("Re / ply / ab / out")
            <li key={l.id} data-glide={l.id} className="rounded-xl border border-edge px-3 py-2.5">
              <div className="leading-snug">
                {l.what}
                {l.who ? <span className="text-dim"> · {l.who}</span> : null}
                {l.due ? <span className="text-dim"> · by {l.due}</span> : null}
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <span className="text-xs text-dim">{l.direction === "i_owe" ? "you owe" : "owed to you"}</span>
                {draftFor.has(l.id) && (
                  <button aria-expanded={drafting === l.id} className={`chip py-0.5 text-[12px] ${drafting === l.id ? "chip-glow" : ""}`} title={`${NAME} has a follow-up written`}
                    onClick={() => setDrafting(drafting === l.id ? null : l.id)}>
                    Follow up · {draftFor.get(l.id)!.waited_days}d
                  </button>
                )}
                <span className="ml-auto flex items-center gap-2">
                  <button className="btn" onClick={() => void act.run(() => post(`/api/loops/${l.id}/close`, { status: "closed" }).then(done))}>Close</button>
                  <button className="text-xs text-dim" onClick={() => void act.run(() => post(`/api/loops/${l.id}/close`, { status: "dropped" }).then(done))}>drop</button>
                </span>
              </div>
              {drafting === l.id && draftFor.get(l.id) && <FollowUpDraft d={draftFor.get(l.id)!} />}
            </li>
          ))}
        </ul>
        {sorted.length > 4 && (
          <button className="mt-2 text-xs text-faint underline underline-offset-2" onClick={() => setAllLoops((v) => !v)}>
            {allLoops ? "Less" : `More (${sorted.length - 4})`}
          </button>
        )}
        {adding && <form
          className="mt-3 flex flex-wrap gap-2 [&>*]:min-w-0 [&>input:first-child]:basis-full [&>*]:flex-1 [&>button]:flex-none"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run(() => post("/api/loops", loop).then(() => { setLoop({ what: "", who: "", direction: "i_owe", due: "" }); done(); }));
          }}
        >
          <input aria-label="What" className="input" placeholder="What" value={loop.what} onChange={(e) => setLoop({ ...loop, what: e.target.value })} />
          <input aria-label="Who" className="input" placeholder="Who" value={loop.who} onChange={(e) => setLoop({ ...loop, who: e.target.value })} />
          <select aria-label="Who owes whom" className="input" value={loop.direction} onChange={(e) => setLoop({ ...loop, direction: e.target.value })}>
            <option value="i_owe">you owe</option>
            <option value="owed_to_me">owed to you</option>
          </select>
          <input aria-label="Due date" className="input" type="date" value={loop.due} onChange={(e) => setLoop({ ...loop, due: e.target.value })} />
          <button className="btn-primary" disabled={!loop.what.trim()}>Add</button>
        </form>}
      </div>
      {act.error && <p className="text-xs text-bad">{act.error}</p>}
    </div>
  );

  return (
    <Sections id="Tasks" items={[
      { key: "inbox", label: "Inbox", badge: inbox.data?.pending.length,
        render: () => <><WatchList version={basil.version} /><InboxActions basil={basil} /></> },
      { key: "board", label: "Tasks & loops", badge: open.filter((t) => t.state === "waiting_on_you").length, render: () => board },
      { key: "waiting", label: "Waiting", render: () => <Waiting version={basil.version} /> },
      { key: "shopping", label: "Lists", render: () => <div className="grid items-start gap-3 md:grid-cols-2">
        {shopping.data?.shopping.length
          ? <ShoppingCard items={shopping.data.shopping} reload={shopping.reload} />
          : <p className="px-1 text-sm text-faint">{shopping.data ? "The shopping list is empty." : shopping.error ? "Couldn't load the list." : "Loading…"}</p>}
        {Object.entries(shopping.data?.lists ?? {}).map(([name, items]) => <ShoppingCard key={name} list={name} items={items} reload={shopping.reload} />)}
      </div> },
      { key: "briefing", label: "Briefing", render: () => (
        <div className="space-y-3">
          <BriefingCard basil={basil} />
          <button className="btn" disabled={act.busy} onClick={() => void act.run(runCheckin)}>
            {act.busy ? "Checking…" : "Run a check-in now"}
          </button>
        </div>
      ) },
    ]} />
  );
}
