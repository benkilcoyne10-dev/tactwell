import { Suspense, lazy, useEffect, useRef, useState, type ReactNode } from "react";
import { post } from "../api";
import { openBrainDump } from "../braindump";
import { NAME } from "../brand";
import { CAPTURE, downNow } from "../outbox";
import { isIosDevice, onHomeScreen } from "../ios";
import { loadSnoozed, nextStep, saveSnoozed, snooze, type Step } from "../phoneHome";
import { currentWeather } from "../reviewToday";
import type { Basil } from "../useBasil";
import { useReach } from "../useReach";
import { startTalk } from "../useTalk";
import { MissionRemote } from "./MissionModes";
import Icon from "./Icon";
import Orb from "./Orb";
import RadialMenu from "./RadialMenu";
import { DayRead, HourStrip, WeatherPill, greetFor, type TodayFeed, type WeatherFeed } from "./Today";
import { toast } from "./Toasts";
import { REFRESH_EVENT, useData } from "./useData";
import { useSwipeAway } from "./useSwipeAway";

const IphoneHome = lazy(() => import("./IphoneHome"));
const SAFARI_TAB = isIosDevice(navigator.userAgent, navigator.maxTouchPoints ?? 0) && !onHomeScreen();

/** Today on a phone, all of it above the tab bar: the orb (tap to talk), the one next step, a line to catch a
 *  thought, and what was handled. The rest of the day is a scroll away. `children` is overwhelm mode's single card. */
export default function PhoneHome({ feed, basil, w, onTab, onChange, children }: {
  feed: TodayFeed | null; basil: Basil; w: WeatherFeed | null; onTab: (tab: string) => void; onChange: () => void; children?: ReactNode;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now()), 30_000); return () => window.clearInterval(id); }, []);
  useEffect(() => { const id = window.setTimeout(() => void import("./TalkSheet").catch(() => {}), 1500); return () => window.clearTimeout(id); }, []); // so the first talk opens at once
  const [hourly, setHourly] = useState(false);
  const { down, lastUp } = useReach(basil.connected);
  const wx = w && currentWeather(w, new Date(now));
  const gone = down ? downNow(navigator.onLine !== false, lastUp, now, basil.outbox.length - basil.held.length) : null;
  const busy = basil.orb === "thinking" ? "Working on it" : basil.orb === "listening" ? "Listening" : basil.orb === "speaking" ? "Speaking" : "";
  return (
    <section aria-label="Right now" className="mx-auto flex w-full max-w-xl flex-col gap-3 px-1">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="page-title text-[22px] leading-tight">{greetFor(new Date(now).getHours())}{feed?.user_name ? `, ${feed.user_name}` : ""}</h1>
          <button className="tap mt-0.5 text-left text-[13px] text-faint" onClick={() => onTab("Rewind")} title="Look back at any day">
            {new Date(now).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
          </button>
        </div>
        {wx && <WeatherPill w={wx} open={hourly} onToggle={() => setHourly((x) => !x)} />}
      </div>
      {wx && hourly && <HourStrip w={wx} />}

      <div className="flex flex-col items-center text-center">
        <RadialMenu basil={basil}><button onClick={startTalk} aria-label={gone ? `${NAME} is out of reach. Type something for later` : `Talk to ${NAME}`} className="press rounded-full">
          <Orb state={gone ? "offline" : basil.orb} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={104} />
        </button></RadialMenu>
        {gone ? (
          <div role="status" className="animate-rise">
            <p className="mt-2 text-[19px] font-semibold tracking-[-0.02em]">{gone.title}</p>
            <p className="mx-auto mt-1 max-w-[22rem] text-[14px] leading-relaxed text-dim">{gone.detail}</p>
            <button className="btn mt-3 h-11 px-5" onClick={() => { window.dispatchEvent(new Event(REFRESH_EVENT)); basil.refresh(); }}>Try again</button>
          </div>
        ) : basil.caption
          ? <p key={basil.caption} aria-live="polite" className="mt-2 line-clamp-3 animate-rise text-[17px] leading-snug">{basil.caption}</p>
          : busy ? <p className="mt-2 text-[14px] text-dim">{busy}</p> : <div className="-mt-1 min-h-6">{feed && !feed.read?.facts?.length ? <p className="text-[14px] text-faint">Tap to talk</p> : <DayRead read={feed?.read} onTab={onTab} />}</div>}
      </div>

      <MissionRemote basil={basil} />
      {children ?? <NextStep feed={feed} now={now} down={!!gone} onTab={onTab} onChange={onChange} />}
      <Capture basil={basil} down={!!gone || !basil.connected} />
      {SAFARI_TAB && <Suspense fallback={null}><IphoneHome /></Suspense>}
      <Handled version={basil.version} />
    </section>
  );
}

function NextStep({ feed, now, down, onTab, onChange }: { feed: TodayFeed | null; now: number; down: boolean; onTab: (tab: string) => void; onChange: () => void }) {
  const [away, setAway] = useState(loadSnoozed);
  const [busy, setBusy] = useState(false);
  const step = nextStep(feed, now, away);
  const put = (s: Step, ms: number) => setAway((a) => { const next = snooze(a, s.key, Date.now() + ms, Date.now()); saveSnoozed(next); return next; });
  const later = () => { if (step?.later) put(step, step.later); };
  const swipe = useSwipeAway(step?.later ? later : undefined);
  if (!feed) return <div className="deck-card h-40 animate-pulse" />;
  if (!step) {
    return (
      <div className="deck-card flex items-center gap-3 p-4">
        <span className="icon-tile hue-basil"><Icon name="sun" size={17} /></span>
        <p className="text-[15px] font-medium">Nothing needs you right now.</p>
      </div>
    );
  }
  const done = async () => {
    const d = step.done!;
    if (!d.post) { put(step, 24 * 3600_000); return; }
    setBusy(true);
    try {
      await post(d.post, d.body);
      navigator.vibrate?.(15);
      toast(`Done: ${step.title}`, { icon: step.icon, tone: "done" });
      put(step, 10 * 60_000); // gone at once; the PC's own answer takes over
      onChange();
    } catch { toast("That didn't go through. It's still on your list.", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  return (
    <article key={step.key} {...swipe} className="deck-card deck-card-glow animate-rise touch-pan-y p-4" aria-label="Your next step">
      <div className="flex items-center gap-2.5">
        <span className={`icon-tile icon-tile-sm hue-${step.hue}`}><Icon name={step.icon} size={14} /></span>
        <span className="deck-eyebrow min-w-0 truncate">{step.label}</span>
      </div>
      <h2 className="mt-2.5 line-clamp-2 text-[20px] font-semibold leading-snug tracking-[-0.025em]">{step.title}</h2>
      {step.detail && <p className="mt-1 line-clamp-2 text-[14.5px] leading-relaxed text-dim">{step.detail}</p>}
      {(step.done || step.open || step.later) && (
        <div className="mt-3.5 flex items-center gap-2">
          {step.done && <button className="btn-primary h-11 min-w-24 px-5 text-[15px]" disabled={busy || (down && !!step.done.post)} onClick={() => void done()}>{step.done.label}</button>}
          {step.open?.tab && <button className={`${step.done ? "btn" : "btn-primary"} h-11 px-5 text-[15px]`} onClick={() => onTab(step.open!.tab!)}>{step.open.label}</button>}
          {step.open?.href && <a className="btn h-11 px-4" href={step.open.href} target="_blank" rel="noreferrer">{step.open.label}</a>}
          {step.later && <button className="btn-ghost ml-auto h-11 px-3 text-[14px]" onClick={later}>Not now</button>}
        </div>
      )}
      {down && !!step.done?.post && (
        <p className="mt-2 text-[13px] text-faint">{step.done.label} needs your PC.{step.later ? " Not now works without it." : ""}</p>
      )}
    </article>
  );
}

type HandledFeed = { items: { id: number | string; title: string }[]; more: number; own: { text: string; undo_id?: number }[] };

/** What got done without being asked, newest first; one that can still be taken back has Undo. */
function Handled({ version }: { version: number }) {
  const { data, reload } = useData<HandledFeed>("/api/handled/own", version, 5 * 60_000);
  const [busy, setBusy] = useState(0);
  if (!data) return null;
  const rows = data.own.slice(0, 2);
  const rest = data.own.length - rows.length + data.more;
  const undo = async (id: number) => {
    setBusy(id);
    try { await post("/api/undo", { id }); toast("Put back", { tone: "done" }); await reload(); }
    catch { toast("That can't be undone any more", { tone: "warn" }); }
    finally { setBusy(0); }
  };
  return (
    <section className="deck-card px-4 py-3.5" aria-label="Handled for you">
      <h2 className="deck-eyebrow">Handled for you</h2>
      {rows.length ? (
        <ul className="mt-1.5 flex flex-col">
          {rows.map((r, i) => (
            <li key={i} className="flex min-h-9 items-center gap-2.5 text-[14.5px] leading-snug">
              <span className="text-glow" aria-hidden>✓</span>
              <span className="line-clamp-2 min-w-0 flex-1 py-1">{r.text}</span>
              {r.undo_id != null && <button className="btn-ghost -mr-2 h-11 shrink-0 px-3 text-[13px]" disabled={busy === r.undo_id} onClick={() => void undo(r.undo_id!)}>Undo</button>}
            </li>
          ))}
          {rest > 0 && <li className="pt-1 text-[13px] text-faint">and {rest} more</li>}
        </ul>
      ) : <p className="mt-1 text-[14px] leading-relaxed text-dim">Nothing yet today. What {NAME} finishes without being asked shows up here.</p>}
    </section>
  );
}

/** One line to catch a thought or a photo. Online it is sorted and shown before it is filed; offline it waits here. */
function Capture({ basil, down }: { basil: Basil; down: boolean }) {
  const [text, setText] = useState("");
  const pick = useRef<HTMLInputElement | null>(null);
  const save = () => {
    const t = text.trim();
    if (!t) return;
    setText("");
    if (!down) { openBrainDump(t); return; }
    basil.send(`${CAPTURE}${t}`);
    toast("Kept on this phone. It goes when your PC is back.", { icon: "phone", tone: "done" });
  };
  const photo = async (file?: File) => {
    if (!file) return;
    try {
      // the share sheet's own way in: the chat opens with the picture and asks what to do with it
      const path = `/shared/photo-${Date.now()}`;
      await (await caches.open("basil-share")).put(path, new Response(file, { headers: { "Content-Type": file.type || "image/jpeg" } }));
      window.dispatchEvent(new CustomEvent("basil:prefill", { detail: "" }));
      window.dispatchEvent(new CustomEvent("basil:share", { detail: { title: "", text: "", url: "", images: [path] } }));
    } catch { toast("That photo couldn't be read. Try again.", { tone: "warn" }); }
  };
  return (
    <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <div className="deck-card flex h-[52px] min-w-0 flex-1 items-center rounded-full pl-5 pr-1.5 focus-within:ring-1 focus-within:ring-glow/50">
        <input aria-label="Capture a thought" value={text} onChange={(e) => setText(e.target.value)} placeholder="Catch a thought" enterKeyHint="done"
          className="h-full min-w-0 flex-1 bg-transparent text-[16px] outline-none placeholder:text-faint" />
        {text.trim()
          ? <button className="btn-primary h-10 w-10 p-0" aria-label="Capture it"><Icon name="send" size={17} /></button>
          : <button type="button" className="btn-ghost h-10 w-10 p-0" aria-label="Capture a photo" onClick={() => pick.current?.click()}><Icon name="camera" size={19} /></button>}
      </div>
      <input ref={pick} type="file" accept="image/*" className="hidden" onChange={(e) => { void photo(e.target.files?.[0]); e.target.value = ""; }} />
    </form>
  );
}
