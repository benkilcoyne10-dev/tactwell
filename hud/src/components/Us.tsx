import { NAME } from "../brand";
import { md, wmd } from "../clock";
import { useState } from "react";
import { api, del, post } from "../api";
import type { Basil } from "../useBasil";
import { EMPTY, useWit, WIT_HELP, type Wit } from "../voice";
import Avatar from "./Avatar";
import { toast } from "./Toasts";
import CountUp from "./CountUp";
import { useData } from "./useData";
import { MOOD, T, withAlpha } from "../tokens";
import { clamp, clearSaved, groupMoments, initials, learnedChips, needsHint, relationHue } from "../us";

import type { BondOut } from "./MoodLine";
// Today's mood line moved to MoodLine.tsx so Today doesn't load this whole page; re-exported for anything that
// still imports it from here
export { MoodLine, type MoodNow } from "./MoodLine";

const COLORS = MOOD;
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

type Question = { id: number; text: string; evidence: string; kind: "pattern" | "guess" };

/** Basil's guesses about the user that he hasn't confirmed: a yes or no each, nothing changes until he answers. */
function PendingQuestions({ version }: { version: number }) {
  const { data, reload } = useData<{ questions: Question[]; total: number }>("/api/us/questions", version, 10 * 60000);
  const [busy, setBusy] = useState<number | null>(null);
  const [at, setAt] = useState(0);
  const [why, setWhy] = useState(false);
  const list = data?.questions ?? [];
  if (!list.length) return null; // nothing to ask: no empty card
  const i = at % list.length;
  const q = list[i];
  const total = Math.max(data?.total ?? list.length, list.length);
  const answer = (q: Question, a: "yes" | "no") => {
    setBusy(q.id);
    void post(`/api/memories/${q.id}/answer`, { answer: a })
      .then(() => { toast(a === "yes" ? "Got it, I'll use that" : "Noted, I won't guess that again"); void reload(); })
      .catch((e: Error) => toast(e.message || "Couldn't save that"))
      .finally(() => { setBusy(null); setWhy(false); });
  };
  return (
    <div className="deck-card p-4">
      <div className="flex items-baseline gap-2">
        <span className="deck-eyebrow">Am I right?</span>
        <span className="font-mono text-[11px] text-faint">{i + 1} of {total}</span>
        {list.length > 1 && (
          <button className="ml-auto text-[11.5px] text-faint hover:text-dim" onClick={() => { setAt(i + 1); setWhy(false); }}>Skip</button>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-start gap-x-3 gap-y-2">
        <span className="min-w-0 flex-1 basis-56 text-[15px] leading-snug">{q.text}</span>
        <span className="flex shrink-0 gap-1.5">
          <button className="chip chip-glow py-0.5 text-[12px]" disabled={busy === q.id} onClick={() => answer(q, "yes")}>Yes</button>
          <button className="chip py-0.5 text-[12px]" disabled={busy === q.id} onClick={() => answer(q, "no")}>No</button>
        </span>
      </div>
      {q.evidence && (
        <button className="mt-2 block text-left text-[11.5px] text-faint hover:text-dim" aria-expanded={why} onClick={() => setWhy((o) => !o)}
          title="Guesses change nothing until you say yes; a no is remembered so I don't ask again.">
          {why ? `${q.kind === "pattern" ? "From your data: " : "From what you said: "}${q.evidence}` : "Why I think so"}
        </button>
      )}
    </div>
  );
}

type Mute = { id: string; type: "kind" | "key"; label: string; at: string };

/** What the user told Basil to stop mentioning, each with an undo. Hidden when there's nothing muted. */
function Muted({ version }: { version: number }) {
  const { data, reload } = useData<{ muted: Mute[] }>("/api/headsup/muted", version, 10 * 60000);
  const [busy, setBusy] = useState<string | null>(null);
  const list = data?.muted ?? [];
  if (!list.length) return null;
  const undo = (m: Mute) => {
    setBusy(m.id);
    void del(`/api/headsup/muted?id=${encodeURIComponent(m.id)}`)
      .then(() => { toast(`I'll mention ${m.type === "kind" ? m.label : "that"} again`); void reload(); })
      .catch((e: Error) => toast(e.message || "Couldn't undo that"))
      .finally(() => setBusy(null));
  };
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-3">Things I've stopped mentioning</div>
      <ul className="flex flex-col gap-2">
        {list.map((m) => (
          <li key={m.id} className="flex items-center gap-3">
            <span className="min-w-0 flex-1 truncate text-[13.5px]">{m.type === "kind" ? cap(m.label) : `“${m.label}”`}</span>
            {m.at && <span className="shrink-0 font-mono text-[11px] text-faint">
              since {md(m.at)}</span>}
            <button className="chip shrink-0 py-0.5 text-[12px]" disabled={busy === m.id} onClick={() => undo(m)}>Undo</button>
          </li>
        ))}
      </ul>
      <p className="mt-2.5 text-[11.5px] text-faint">You asked me to stop. Say “you can tell me about … again” or tap Undo.</p>
    </div>
  );
}

type Cooldown = { kind: string; name: string; wait: string; since: number };
type Bar = { kind: string; name: string; days_left: number; reason: string };

/** Kinds of notice the user kept marking "not useful": Basil waits longer between them. Undo resets the wait. */
function Cooldowns({ version }: { version: number }) {
  const { data, reload } = useData<{ cooldowns: Cooldown[]; bars?: Bar[] }>("/api/cooldowns", version, 10 * 60000);
  const [busy, setBusy] = useState<string | null>(null);
  const list = data?.cooldowns ?? [];
  const bars = data?.bars ?? [];
  if (!list.length && !bars.length) return null;
  const undo = (c: { kind: string; name: string }) => {
    setBusy(c.kind);
    void del(`/api/cooldowns?kind=${encodeURIComponent(c.kind)}`)
      .then(() => { toast(`${c.name}: back to normal`); void reload(); })
      .catch((e: Error) => toast(e.message || "Couldn't undo that"))
      .finally(() => setBusy(null));
  };
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-3">Spacing out</div>
      <ul className="flex flex-col gap-2">
        {list.map((c) => (
          <li key={c.kind} className="flex items-center gap-3">
            <span className="min-w-0 flex-1 truncate text-[13.5px]">{c.name}</span>
            <span className="chip shrink-0 py-0.5 text-[12px]">at most every {c.wait}</span>
            <button className="chip shrink-0 py-0.5 text-[12px]" disabled={busy === c.kind} onClick={() => undo(c)}>Undo</button>
          </li>
        ))}
        {bars.map((b) => (
          <li key={`bar-${b.kind}`} className="flex items-center gap-3" title={b.reason}>
            <span className="min-w-0 flex-1 truncate text-[13.5px]">{b.name}</span>
            <span className="chip shrink-0 py-0.5 text-[12px]">only the specific ones, {b.days_left} d</span>
            <button className="chip shrink-0 py-0.5 text-[12px]" disabled={busy === b.kind} onClick={() => undo(b)}>Undo</button>
          </li>
        ))}
      </ul>
      <p className="mt-2.5 text-[11.5px] text-faint">You marked these “not useful” twice in a week, so I wait longer between them. Three dismissals in a row raise the bar for a week: only lines with a number, a time or a change get through. A “useful” tap resets it.</p>
    </div>
  );
}

type Decision = { id: number; what: string; why: string; topic: string; day: string };

/** Recent decisions the user made in chat, with when and why ("what did we decide about X?" answers from these). */
function Decisions({ version }: { version: number }) {
  const { data, reload } = useData<{ decisions: Decision[] }>("/api/decisions", version, 10 * 60000);
  const list = data?.decisions ?? [];
  if (!list.length) return null; // nothing decided yet: no empty card
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-3">Decisions</div>
      <ul className="flex flex-col gap-2.5">
        {list.map((d) => (
          <li key={d.id} className="group flex items-start gap-3">
            <span className="w-14 shrink-0 font-mono text-[11px] text-faint">
              {md(`${d.day}T12:00`)}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-[13.5px] leading-snug">{d.what}</span>
              {(d.why || d.topic) && <span className="block text-[12px] text-dim">{d.why}{d.why && d.topic ? " · " : ""}{d.topic && <span className="text-faint">{d.topic}</span>}</span>}
            </span>
            <button className="text-[11px] text-faint hover:text-bad"
              aria-label={`Forget: ${d.what}`}
              onClick={() => window.confirm(`Forget this decision?\n\n${d.what}`) && void api(`/api/decisions/${d.id}`, { method: "DELETE" }).then(() => { toast("Forgotten"); void reload(); })}>
              forget
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

type Learned = { id: number; kind: string; content: string; at: string };

/** Evenings: one line of what Basil saved about you today, each item one tap to undo. */
function LearnedToday({ version }: { version: number }) {
  const { data, reload } = useData<{ items: Learned[]; evening: boolean; line: string }>("/api/learned-today", version, 10 * 60000);
  const [open, setOpen] = useState(false);
  if (!data?.evening || !data.items.length) return null;
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-2">What I learned today</div>
      <button className="flex flex-wrap items-center gap-2 text-left hover:brightness-125" aria-expanded={open} onClick={() => setOpen((o) => !o)} title={data.line}>
        <span className="deck-display text-[24px] leading-none"><CountUp value={data.items.length} /></span>
        {learnedChips(data.items).map((c) => <span key={c} className="chip py-0.5 text-[11.5px]">{c}</span>)}
        <span className="text-[12px] text-faint">{open ? "hide" : "review"}</span>
      </button>
      {open && (
        <ul className="mt-3 flex flex-col gap-2">
          {data.items.map((m) => (
            <li key={m.id} className="flex items-start gap-3">
              <span className="w-16 shrink-0 font-mono text-[11px] text-faint">{m.at}</span>
              <span className="min-w-0 flex-1 text-[13px] leading-snug">
                {m.kind === "rule" && <span className="chip mr-1.5 py-0 text-[10.5px]">rule</span>}{m.content}
              </span>
              <button className="shrink-0 text-[11px] text-faint hover:text-bad" aria-label={`Undo: ${m.content}`}
                onClick={() => void api(`/api/learned-today/${m.id}`, { method: "DELETE" })
                  .then(() => { toast("Undone: I won't keep that"); void reload(); })
                  .catch(() => toast("Couldn't undo that one"))}>
                undo
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

type Lesson = { id: number; text: string; uses: number; correction: string };

/** What corrections taught: one line each, where it came from, and one tap to forget it. Hidden until there is one. */
function Lessons({ version }: { version: number }) {
  const { data, reload } = useData<{ items: Lesson[] }>("/api/lessons-learned", version, 10 * 60000);
  const [open, setOpen] = useState(false);
  const items = data?.items ?? [];
  if (!items.length) return null;
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-2">What I've learned from you</div>
      <button className="flex flex-wrap items-center gap-2 text-left hover:brightness-125" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="deck-display text-[24px] leading-none"><CountUp value={items.length} /></span>
        <span className="text-[13px] text-dim">{items.length === 1 ? "correction kept" : "corrections kept"}</span>
        <span className="text-[12px] text-faint">{open ? "hide" : "review"}</span>
      </button>
      {open && (
        <ul className="mt-3 flex flex-col gap-2">
          {items.map((l) => (
            <li key={l.id} className="flex items-start gap-3">
              <span className="min-w-0 flex-1 text-[13px] leading-snug">
                {l.text}
                {l.correction && <span className="block text-[11.5px] text-faint">From: "{l.correction}"{l.uses ? ` · used ${l.uses}×` : ""}</span>}
              </span>
              <button className="shrink-0 text-[11px] text-faint hover:text-bad" aria-label={`Forget: ${l.text}`}
                onClick={() => void api(`/api/lessons-learned/${l.id}`, { method: "DELETE" })
                  .then(() => { toast("Forgotten: I'll go by your words"); void reload(); })
                  .catch(() => toast("Couldn't forget that one"))}>
                forget
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

type Note = { id: number; kind: string; text: string; day: string; done: number };
type Person = {
  id: number; name: string; relation: string; birthday: string; next_birthday: string; birthday_in: number | null;
  gift_timing?: { order_by: string; order_in: number; shipping_days: number; basis: string; handled: boolean } | null;
  gifts: Note[]; jots: Note[]; last_talked: string; days_since_talked: number | null; touch_days: number; overdue: boolean;
};

const ago = (d: number | null) => d === null ? "" : d === 0 ? "talked today" : d === 1 ? "talked yesterday" : `talked ${d} d ago`;
const bday = (p: Person) => {
  if (!p.next_birthday || p.birthday_in === null) return "";
  const day = md(`${p.next_birthday}T12:00`);
  return p.birthday_in === 0 ? `Birthday today` : p.birthday_in <= 30 ? `Birthday ${day} · in ${p.birthday_in} d` : `Birthday ${day}`;
};

/** Your people: birthdays, gift ideas you mentioned, when you last talked. Tell Basil in chat, or tap here. */
function People({ version }: { version: number }) {
  const { data, reload } = useData<{ people: Person[] }>("/api/people", version, 10 * 60000);
  const [open, setOpen] = useState<number | null>(null);
  const [idea, setIdea] = useState("");
  const [who, setWho] = useState("");
  const list = data?.people ?? [];
  const act = (p: Promise<unknown>, said: string, saved?: () => void) =>
    void p.then(() => { saved?.(); toast(said); void reload(); }).catch((e: Error) => toast(e.message));
  return (
    <div className="deck-card p-4">
      <div className="deck-eyebrow mb-3">Your people</div>
      <ul className="flex flex-col divide-y divide-white/5">
        {list.map((p) => (
          <li key={p.id} className="py-2 first:pt-0 last:pb-0">
            <button className="flex w-full items-center gap-3 text-left" onClick={() => { setOpen(open === p.id ? null : p.id); setIdea(""); }}
              aria-expanded={open === p.id}>
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-[13px] font-semibold"
                style={{ background: withAlpha(relationHue(p.relation), 0.16), color: relationHue(p.relation) }} aria-hidden>
                {initials(p.name)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="text-[14px]">{p.name}</span>
                {p.relation && <span className="chip ml-2 py-0 text-[10.5px]" style={{ color: relationHue(p.relation) }}>{p.relation}</span>}
                <span className="block truncate text-[12px] text-dim">
                  {[bday(p), ago(p.days_since_talked), p.gifts.length ? `${p.gifts.length} gift idea${p.gifts.length === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · ") || "no dates yet"}
                </span>
              </span>
              {p.overdue && <span className="chip chip-warn py-0.5 text-[11px]">been a while</span>}
              {p.gift_timing && !p.gift_timing.handled && p.birthday_in !== null && p.birthday_in > 0 && p.gift_timing.order_in <= 14 && (
                <span className={`chip py-0.5 text-[11px] ${p.gift_timing.order_in < 0 ? "chip-warn" : "chip-warm"}`}
                  title={`Your deliveries take about ${p.gift_timing.shipping_days} days${p.gift_timing.basis === "assumed" ? ` (assumed until ${NAME} has timed 3)` : ""}`}>
                  {p.gift_timing.order_in < 0 ? "too late to ship" : p.gift_timing.order_in === 0 ? "order today"
                    : `order by ${md(`${p.gift_timing.order_by}T12:00`)}`}
                </span>
              )}
              {p.birthday_in !== null && p.birthday_in <= 7 && <span className="chip chip-glow py-0.5 text-[11px]">birthday soon</span>}
            </button>
            {open === p.id && (
              <div className="mt-2 space-y-2 pl-1 text-[12.5px]">
                {p.gifts.map((g) => (
                  <div key={g.id} className="flex items-center gap-2">
                    <span className="flex-1 text-dim"><span className="label mr-2 text-faint">Gift</span>{g.text}</span>
                    <button className="text-[11px] text-faint hover:text-glow" onClick={() => act(post(`/api/people/notes/${g.id}/given`), "Marked as given")}>given</button>
                  </div>
                ))}
                {p.jots.map((n) => <div key={n.id} className="text-faint">· {n.text}</div>)}
                <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (idea.trim()) act(post(`/api/people/${p.id}/notes`, { kind: "gift", text: idea }), "Gift idea saved", () => setIdea(clearSaved(idea))); }}>
                  <input aria-label="Gift idea" value={idea} onChange={(e) => setIdea(e.target.value)} placeholder={`Gift idea for ${p.name}`}
                    className="min-w-0 flex-1 rounded-lg border border-edge bg-transparent px-2 py-1 outline-none focus:border-glow/50" />
                  <button type="button" className="chip py-0.5 text-[11.5px]" onClick={() => act(post(`/api/people/${p.id}/notes`, { kind: "talked" }), `Logged: talked to ${p.name}`)}>talked today</button>
                </form>
              </div>
            )}
          </li>
        ))}
      </ul>
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (who.trim().length > 1) act(post("/api/people", { name: who.trim() }), `Added ${who.trim()}`, () => setWho(clearSaved(who))); }}>
        <input aria-label="Add someone" value={who} onChange={(e) => setWho(e.target.value)} placeholder="Add someone"
          className="min-w-0 flex-1 rounded-lg border border-edge bg-transparent px-2 py-1 text-[12.5px] outline-none focus:border-glow/50" />
      </form>
      {needsHint(list) && <p className="mt-2 text-[11.5px] text-faint">Say "Alex's birthday is March 14" or "Alex wants a travel mug" and {NAME} files it.</p>}
    </div>
  );
}

/** You and Basil: how he's feeling, how the last days felt, and the moments you share. */
type DayMood = { feeling: string; why: string; intensity: number };

/** The two-week mood log as a coloured strip; tap a day (phone-friendly, not just hover) for why. */
function MoodStrip({ days }: { days: [string, DayMood][] }) {
  const [picked, setPicked] = useState<string | null>(null);
  const sel = days.find(([d]) => d === picked);
  const dayName = (d: string) => wmd(`${d}T12:00`);
  return (
    <div className="mt-4">
      <div className="mb-1.5 text-[11px] text-faint">How the last days felt · tap a day</div>
      <div className="flex gap-1">
        {days.map(([d, v]) => (
          <button key={d} type="button" aria-label={`${dayName(d)}: ${v.feeling}`} aria-pressed={d === picked}
            onClick={() => setPicked(d === picked ? null : d)}
            className={`h-6 flex-1 rounded-md transition-transform ${d === picked ? "scale-y-125 ring-1 ring-white/40" : ""}`}
            style={{ background: COLORS[v.feeling] ?? T.glow, opacity: 0.25 + v.intensity * 0.7 }} />
        ))}
      </div>
      {sel && (
        <div className="mt-2 text-[12px] leading-snug text-dim">
          <span style={{ color: COLORS[sel[1].feeling] ?? T.glow }}>{dayName(sel[0])} · {sel[1].feeling}</span>
          {sel[1].why && <> because {sel[1].why}</>}
        </div>
      )}
    </div>
  );
}

/** Today's dry aside: one line from real data, once a day, only when wit is on and nothing's wrong. */
function Aside({ version }: { version: number }) {
  const text = useData<{ text: string }>("/api/us/aside", version, 30 * 60000).data?.text;
  if (!text) return null;
  return (
    <p className="relative mt-4 border-l-2 border-white/10 pl-3 text-[13.5px] italic leading-relaxed text-dim">
      {text}
    </p>
  );
}

export default function Us({ basil }: { basil: Basil }) {
  const { data } = useData<BondOut>("/api/bond", basil.version, 10 * 60000);
  const saved = useWit(basil.version);
  // the chip moves the moment it's tapped; the saved value takes over once Basil confirms it
  const [picked, setPicked] = useState<Wit | null>(null);
  const [about, setAbout] = useState(false);
  const [allMoments, setAllMoments] = useState(false);
  const wit = picked ?? saved;
  if (!data) return <div className="deck-card h-48 animate-pulse" />;
  const pickWit = (w: Wit) => {
    setPicked(w);
    void post("/api/persona", { wit: w })
      .then(() => toast(`Wit: ${w}`))
      .catch(() => { setPicked(null); toast("Couldn't change the wit setting", { tone: "warn" }); });
  };
  const { mood, us, last_days } = data;
  const moments = clamp(groupMoments(us.moments), 3, allMoments);
  const days = Object.entries(last_days).sort(([a], [b]) => a.localeCompare(b)).slice(-14);
  const met = new Date(`${us.met}T12:00`).toLocaleDateString([], { month: "long", day: "numeric", year: "numeric" });
  const nextA = us.next_anniversary;
  const nextLine = nextA
    ? `${nextA.label} ${nextA.days === 0 ? "today" : nextA.days === 1 ? "tomorrow"
      : `on ${md(`${nextA.date}T12:00`)} · ${nextA.days} days`}`
    : "";
  return (
    <div className="space-y-4">
      <div className="deck-card deck-card-glow relative overflow-hidden p-6">
        <div className="relative flex items-center gap-4">
          <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl" style={{ background: `${mood.color}18` }}>
            <Avatar size={28} />
          </span>
          <div className="min-w-0">
            <div className="deck-eyebrow">How {NAME}'s feeling</div>
            <div className="deck-display mt-1 text-[26px] leading-tight" style={{ color: mood.color }}>{cap(mood.feeling)}</div>
            <div className="mt-0.5 text-[14px] text-dim">because {mood.why}</div>
          </div>
        </div>
        {mood.also.length > 0 && (
          <div className="relative mt-4 flex flex-wrap gap-2">
            {mood.also.map((a) => (
              <span key={a.feeling + a.why} className="chip py-1 text-[12px]"><span className="dot" style={{ background: COLORS[a.feeling] ?? T.glow }} /> {a.feeling} · {a.why}</span>
            ))}
          </div>
        )}
        <Aside version={basil.version} />
        <button className="relative mt-3 text-[11.5px] text-faint hover:text-dim" aria-expanded={about} onClick={() => setAbout((o) => !o)}>
          {about ? "Less" : "More: what these feelings are"}
        </button>
        {about && (
          <p className="relative mt-1.5 text-[11.5px] leading-relaxed text-faint">
            {NAME}'s feelings are modeled on what's happening in your life, not human emotions, and he'll tell you so if you ask.
            They're there so he reacts like a friend who's paying attention.
          </p>
        )}
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="deck-card p-4">
          <div className="deck-eyebrow mb-3">You and {NAME}</div>
          <div className="flex gap-6">
            <div><div className="deck-display text-[28px] leading-none">Day <CountUp value={us.days_together + 1} /></div><div className="mt-1 text-[11.5px] text-faint">together</div></div>
            <div><div className="deck-display text-[28px] leading-none">{us.conversations}</div><div className="mt-1 text-[11.5px] text-faint">messages</div></div>
          </div>
          <div className="mt-3 text-[12px] text-faint">Since {met}</div>
          {nextLine && <div className="mt-1 text-[12px] text-dim">Next: {nextLine}</div>}
          {days.length > 1 && <MoodStrip days={days} />}
        </div>
        <div className="deck-card p-4">
          <div className="deck-eyebrow mb-3">Moments</div>
          {us.moments.length === 0 && <p className="text-sm text-dim">{EMPTY.moments(wit)}</p>}
          <ol className="relative ml-1.5 border-l border-white/10">
            {moments.shown.map((m, i) => (
              <li key={i} className="relative pb-3 pl-4 last:pb-0">
                <span className="absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-ink" style={{ background: m.source === "basil" ? T.warm : T.glow }} />
                <div className="font-mono text-[11px] text-faint">{md(`${m.date}T12:00`)}</div>
                <div className="text-[13.5px] leading-snug">{m.text}</div>
              </li>
            ))}
          </ol>
          {(moments.hidden > 0 || allMoments) && (
            <button className="mt-2 text-[12px] text-faint hover:text-dim" aria-expanded={allMoments} onClick={() => setAllMoments((o) => !o)}>
              {allMoments ? "Less" : `More (${moments.hidden})`}
            </button>
          )}
        </div>
      </div>

      <PendingQuestions version={basil.version} />
      <LearnedToday version={basil.version} />
      <Lessons version={basil.version} />
      <People version={basil.version} />
      <Decisions version={basil.version} />
      <Muted version={basil.version} />
      <Cooldowns version={basil.version} />

      <div className="deck-card p-4">
        <div className="deck-eyebrow mb-2">{NAME}'s wit</div>
        <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={`How much humor ${NAME} uses`}>
          {(["off", "light", "full"] as Wit[]).map((w) => (
            <button key={w} role="radio" aria-checked={wit === w} className={`chip py-1 capitalize ${wit === w ? "chip-glow" : ""}`}
              onClick={() => pickWit(w)}>{w}</button>
          ))}
        </div>
        <p className="mt-2 text-[12px] text-faint">{WIT_HELP[wit]} He's still brief, honest and never naggy at every setting.
          {wit !== "off" && " Asides in answers come from the local model: with only Claude connected, answers stay plain."}</p>
      </div>
    </div>
  );
}
