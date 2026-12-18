import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { post, withToken } from "../api";
import { smooth } from "../a11y";
import type { Basil } from "../useBasil";
import { PLAY_BRIEFING_KEY, isoDay } from "../lib";
import CouldntLoad from "./CouldntLoad";
import Icon from "./Icon";
import { useAction, useData } from "./useData";

type Chapter = { key: string; label: string; share: number };
type Episode = { date: string; file: string; bytes: number; text: string; chapters?: Chapter[] };

/** The morning briefing as a little podcast: Basil reads it, you play it whenever (phone, coffee).
 * The morning push's Play button lands here with the episode queued and starts it straight away; the audio
 * streams from the PC (range requests), so it begins before the whole file arrives. */
export default function BriefingCard({ basil }: { basil: Basil }) {
  const episodes = useData<Episode[]>("/api/briefing/episodes", basil.version);
  const act = useAction();
  const [pick, setPick] = useState(0);
  const [queued, setQueued] = useState<string | null>(() => {
    try { return sessionStorage.getItem(PLAY_BRIEFING_KEY); } catch { return null; }
  });
  const [blocked, setBlocked] = useState(false); // the browser wanted a tap before playing sound
  const audio = useRef<HTMLAudioElement>(null);
  const [at, setAt] = useState(0); // where playback is, as a share of the episode (for the lit chapter chip)
  const list = episodes.data ?? [];
  const ep = list[pick] ?? list[0];
  const chapters = (ep?.chapters ?? []).filter((c) => c.key !== "intro");
  const lit = chapters.reduce<string | null>((cur, c) => (c.share <= at + 0.001 ? c.key : cur), null);
  const seek = (c: Chapter) => {
    const el = audio.current;
    if (!el) return;
    const go = () => { el.currentTime = c.share * el.duration; void el.play().then(() => setBlocked(false)).catch(() => setBlocked(true)); };
    if (Number.isFinite(el.duration) && el.duration > 0) go();
    else { el.addEventListener("loadedmetadata", go, { once: true }); el.load(); }
  };
  const today = isoDay(new Date()); // this screen's own day: the UTC date is tomorrow's from 6 PM US Central
  const label = (d: string) => (d === today ? "Today" : new Date(`${d}T12:00`).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" }));

  useEffect(() => {
    const on = (e: Event) => setQueued(String((e as CustomEvent).detail ?? ""));
    window.addEventListener("basil:play-briefing", on);
    return () => window.removeEventListener("basil:play-briefing", on);
  }, []);

  // a queued episode: select it, then start it once its <audio> (keyed by file) has mounted
  const [autoplay, setAutoplay] = useState<string | null>(null);
  useEffect(() => {
    if (!queued || !list.length) return;
    const i = list.findIndex((e) => e.file === queued);
    try { sessionStorage.removeItem(PLAY_BRIEFING_KEY); } catch { /* private mode */ }
    setQueued(null);
    if (i < 0) return;
    setPick(i);
    setAutoplay(queued);
  }, [queued, list]);
  useEffect(() => {
    const el = audio.current;
    if (!autoplay || !el || ep?.file !== autoplay) return;
    setAutoplay(null);
    el.scrollIntoView({ block: "center", behavior: smooth() });
    el.play().then(() => setBlocked(false)).catch(() => setBlocked(true));
  }, [autoplay, ep?.file]);

  if (!episodes.data && episodes.error) return <CouldntLoad what="your briefing" retry={() => void episodes.reload()} />;

  return (
    <div className="panel relative overflow-hidden">
      <div className="relative flex flex-wrap items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-warm/10 text-warm"><Icon name="sun" size={19} /></span>
        <div className="min-w-0 flex-1">
          <div className="title">Your briefing</div>
          <div className="text-xs text-faint">{ep ? `${label(ep.date)}, read by ${NAME}` : "No episode yet. Make one, or it arrives at the morning briefing time."}</div>
        </div>
        <button className="btn py-1 text-xs" disabled={act.busy || basil.busy}
          onClick={() => void act.run(() => post("/api/briefing", { speak: false }))}>
          {act.busy ? "Writing…" : ep?.date === today ? "Refresh" : "Make today's"}
        </button>
      </div>
      {ep && (
        <div className="relative mt-4 space-y-3">
          {blocked && (
            <button className="btn-primary flex w-full items-center justify-center gap-2 py-3"
              onClick={() => { void audio.current?.play().then(() => setBlocked(false)).catch(() => undefined); }}>
              <Icon name="speaker" size={16} /> Play {label(ep.date).toLowerCase() === "today" ? "this morning's" : "the"} briefing
            </button>
          )}
          <audio ref={audio} key={ep.file} controls preload="metadata" className="w-full" onPlay={() => setBlocked(false)}
            onTimeUpdate={(e) => { const el = e.currentTarget; if (el.duration > 0) setAt(el.currentTime / el.duration); }}
            src={withToken(`/api/briefing/episodes/${ep.file}`)} />
          {chapters.length > 1 && (
            <div className="flex flex-wrap gap-1.5" aria-label="Briefing chapters">
              {chapters.map((c) => (
                <button key={`${c.key}-${c.share}`} aria-current={lit === c.key} onClick={() => seek(c)}
                  className={`chip py-0.5 text-[11px] ${lit === c.key ? "chip-glow" : ""}`}>{c.label}</button>
              ))}
            </div>
          )}
          {ep.text && <p className="line-clamp-4 text-sm leading-relaxed text-dim">{ep.text}</p>}
          {list.length > 1 && (
            <div className="flex flex-wrap gap-1.5">
              {list.map((e, i) => (
                <button key={e.file} aria-pressed={i === pick} onClick={() => setPick(i)} className={`chip py-0.5 text-[11px] ${i === pick ? "chip-glow" : ""}`}>{label(e.date)}</button>
              ))}
            </div>
          )}
        </div>
      )}
      {act.error && <p className="mt-2 text-xs text-bad">{act.error}</p>}
    </div>
  );
}
