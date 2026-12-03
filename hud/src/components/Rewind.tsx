import { NAME } from "../brand";
import { hm } from "../clock";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Basil } from "../useBasil";
import { useData } from "./useData";
import { Card, TileHead } from "./Tile";
import { eventTitle, placeName } from "../lib";
import { forDay } from "../reviewActions";
import Reel from "./Reel";

type Mood = { feeling: string; why: string; color: string };
type StripDay = {
  date: string; weekday: string; day: number; sleep: number | null; steps: number | null; talk: number; diary: boolean;
  mood?: Mood | null;
};
type Facts = {
  date: string; weekday: string;
  body?: Record<string, number>;
  workouts?: { kind: string; start: string; duration_min: number | null }[];
  events?: { title: string; start: string; all_day: boolean; location: string }[];
  plan_done?: string[];
  mail_in?: { from: string; about: string }[];
  mail_handled?: string[];
  habits_done?: string[];
  talked_to_basil?: { messages: number; first_asks: string[] };
  basil_said?: string[];
};
type DayOut = { facts: Facts; diary?: { text: string } };

const sleepFmt = (h: number) => `${Math.floor(h)}h ${String(Math.round((h % 1) * 60)).padStart(2, "0")}m`;
const timeOf = (iso: string) => hm(iso);

function Section({ icon, title, children }: { icon: string; title: string; children: React.ReactNode }) {
  return (
    <Card className="p-4">
      <TileHead icon={icon} hue="violet" title={title} />
      <div className="mt-3">{children}</div>
    </Card>
  );
}

/** Rewind: a time machine for your days. Pick a day; Basil puts it back together and writes it up. */
export default function Rewind({ basil }: { basil: Basil }) {
  const strip = useData<{ days: StripDay[] }>("/api/rewind", basil.version);
  const days = strip.data?.days ?? [];
  const [picked, setPicked] = useState<string>("");
  const [out, setOut] = useState<DayOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState("");
  const rail = useRef<HTMLDivElement | null>(null);
  // default to yesterday: a finished day reads best
  const current = picked || days[days.length - 2]?.date || days[days.length - 1]?.date || "";

  useEffect(() => {
    if (!current) return;
    let live = true;
    setLoading(true);
    setFailed("");
    void api<DayOut>(`/api/rewind/${current}`).then((r) => { if (live) setOut(r); })
      .catch(() => { if (live) setFailed(current); }).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [current]);
  useEffect(() => { rail.current?.scrollTo({ left: rail.current.scrollWidth }); }, [days.length]);

  const shown = forDay(out, current); // never the last day's story under the newly picked date
  const f = shown?.facts;
  const mood = days.find((d) => d.date === current)?.mood ?? null;
  const label = current ? new Date(`${current}T12:00`).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }) : "";
  const hasAnything = !!f && Object.keys(f).some((k) => !["date", "weekday", "events_error"].includes(k));

  return (
    <div className="space-y-4">
      <Reel version={basil.version} manual />
      <div ref={rail} className="flex gap-1.5 overflow-x-auto pb-1 [scrollbar-width:none]">
        {days.map((d) => {
          const on = d.date === current;
          const level = Math.min(1, (d.talk ? 0.35 : 0) + (d.sleep ? 0.35 : 0) + (d.steps && d.steps > 3000 ? 0.3 : 0));
          return (
            <button key={d.date} onClick={() => setPicked(d.date)}
              className={`flex min-w-[46px] flex-col items-center gap-1 rounded-xl border px-2 py-2 transition-colors ${on ? "border-glow/50 bg-glow/10 text-text" : "border-edge text-dim hover:text-text"}`}>
              <span className="text-[10px] uppercase tracking-wider text-faint">{d.weekday}</span>
              <span className="deck-display text-[17px] leading-none">{d.day}</span>
              <span className="h-1 w-6 rounded-full" style={{ background: `rgba(134,214,176,${0.12 + level * 0.75})` }} />
              {(d.mood || d.diary) && (
                <span className="flex h-1.5 items-center gap-1">
                  {d.mood && <span className="h-1.5 w-1.5 rounded-full" style={{ background: d.mood.color }}
                    title={`${NAME} felt ${d.mood.feeling}: ${d.mood.why}`} />}
                  {d.diary && <span className="h-1 w-1 rounded-full bg-dim" title="Diary written" />}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div className="deck-card deck-card-glow p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="deck-eyebrow text-glow">Rewind · {label}</div>
          {mood && (
            <span className="chip" title={mood.why} style={{ color: mood.color, borderColor: `${mood.color}55` }}>
              <span className="dot" style={{ background: mood.color }} /> {NAME} felt {mood.feeling}
            </span>
          )}
        </div>
        {mood?.why && <div className="mt-1 text-[11.5px] text-faint">because {mood.why}</div>}
        <p className={`mt-2 text-[16px] leading-relaxed ${loading && !shown ? "animate-pulse text-faint" : ""}`}>
          {shown?.diary?.text ?? (loading ? "Putting the day back together…" : "")}
        </p>
        {failed === current && !shown && <p className="mt-2 text-sm text-warn" role="alert">Couldn't load this day. Pick another day, then this one, to try again.</p>}
      </div>

      {f && hasAnything && (
        <div className="grid gap-3 lg:grid-cols-2">
          {f.body && (
            <Section icon="health" title="Body">
              <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
                {f.body.sleep_hours != null && <span><span className="text-faint">Sleep </span>{sleepFmt(f.body.sleep_hours)}</span>}
                {f.body.sleep_score != null && <span><span className="text-faint">Score </span>{f.body.sleep_score}</span>}
                {f.body.hrv != null && <span><span className="text-faint">HRV </span>{Math.round(f.body.hrv)} ms</span>}
                {f.body.resting_hr != null && <span><span className="text-faint">RHR </span>{Math.round(f.body.resting_hr)}</span>}
                {f.body.steps != null && <span><span className="text-faint">Steps </span>{Math.round(f.body.steps).toLocaleString()}</span>}
                {f.body.body_battery != null && <span><span className="text-faint">Battery </span>{f.body.body_battery}</span>}
              </div>
              {f.workouts?.map((w, i) => <div key={i} className="mt-2 text-sm text-dim"><span className="label mr-2 text-faint">Workout</span>{w.kind}{w.start ? ` at ${w.start}` : ""}{w.duration_min ? ` · ${Math.round(w.duration_min)} min` : ""}</div>)}
            </Section>
          )}
          {!!f.events?.length && (
            <Section icon="calendar" title="On the calendar">
              <ul className="space-y-1.5 text-sm">
                {f.events.map((e, i) => (
                  <li key={i} className="flex gap-3"><span className="w-16 shrink-0 font-mono text-[11.5px] text-faint">{e.all_day ? "all day" : timeOf(e.start)}</span>
                    <span className="min-w-0">{eventTitle(e.title)}{placeName(e.location) && <span className="block text-xs text-faint">{placeName(e.location)}</span>}</span></li>
                ))}
              </ul>
            </Section>
          )}
          {(!!f.plan_done?.length || !!f.habits_done?.length) && (
            <Section icon="walk" title="Got done">
              <ul className="space-y-1 text-sm">
                {f.plan_done?.map((t) => <li key={t}><span className="text-glow">✓</span> {t}</li>)}
                {f.habits_done?.map((h) => <li key={h} className="text-dim"><span className="text-glow">✓</span> habit: {h.replace(/_/g, " ")}</li>)}
              </ul>
            </Section>
          )}
          {(!!f.mail_in?.length || !!f.mail_handled?.length) && (
            <Section icon="send" title="Mail">
              <ul className="space-y-1.5 text-sm">
                {f.mail_in?.map((m, i) => <li key={i}><span className="text-text">{m.from}</span> <span className="text-dim">· {m.about}</span></li>)}
              </ul>
              {!!f.mail_handled?.length && <p className="mt-2 text-xs text-faint">Dealt with: {f.mail_handled.join(", ")}</p>}
            </Section>
          )}
          {(f.talked_to_basil || !!f.basil_said?.length) && (
            <Section icon="spark" title={`You and ${NAME}`}>
              {f.talked_to_basil && (
                <p className="text-sm text-dim">{f.talked_to_basil.messages} message{f.talked_to_basil.messages === 1 ? "" : "s"}, starting with
                  “{f.talked_to_basil.first_asks[0]}”</p>
              )}
              {f.basil_said?.map((s, i) => <p key={i} className="mt-1.5 text-xs text-faint">{s}</p>)}
            </Section>
          )}
        </div>
      )}
      {f && !hasAnything && !loading && <p className="text-sm text-dim">Nothing recorded for this day yet. It fills in as you talk to {NAME}, finish plan steps and Garmin syncs.</p>}
    </div>
  );
}
