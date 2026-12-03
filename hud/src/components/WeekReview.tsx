import { NAME } from "../brand";
import { md } from "../clock";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useData } from "./useData";

type Move = { title: string; first_action: string; why: string; due: string; status: "pending" | "added" };
type Review = {
  week_of?: string; generated_at?: string; headline?: string; wins?: string[]; slipped?: string[];
  moves?: Move[]; note_to_self?: string; us?: string;
};

/** The weekly review: last week in a glance, and three moves for the next one, one tap to plan. */
export default function WeekReview({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Review>("/api/review", basil.version);
  const [busy, setBusy] = useState("");
  const [open, setOpen] = useState(false); // the headline and the three moves are the point; details on tap
  const r = data && data.week_of ? data : null;
  const write = async () => { setBusy("run"); try { await post("/api/review/run"); await reload(); } finally { setBusy(""); } };

  if (!r) {
    return (
      <div className="deck-card flex flex-wrap items-center gap-3 p-4">
        <span className="deck-eyebrow">Week in review</span>
        <span className="text-[12.5px] text-dim">{NAME} writes one every Sunday at 6 PM.</span>
        <button className="btn ml-auto px-3 py-1.5 text-xs" disabled={!!busy} onClick={write}>{busy ? "Writing…" : "Write one now"}</button>
      </div>
    );
  }
  return (
    <div className="deck-card deck-card-glow hud-corners p-5">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow text-glow">Week in review</span>
        <span className="text-[11px] text-faint">week of {md(r.week_of + "T12:00")}</span>
        <button className="btn-ghost ml-auto px-2 py-1 text-xs" disabled={!!busy} onClick={write} title="Write a fresh review now">
          <Icon name="spark" size={13} className={busy === "run" ? "animate-spin" : ""} /> {busy === "run" ? "Writing…" : "Refresh"}
        </button>
      </div>
      {r.headline && <p className="deck-display mt-2 text-[18px] leading-snug">{r.headline}</p>}
      {r.us && <p className="mt-1.5 flex items-start gap-1.5 text-[12.5px] leading-snug text-dim">
        <Icon name="spark" size={12} className="mt-[3px] shrink-0 text-glow/70" />{r.us.replace(/^How we've been: /, "Us this week: ")}
      </p>}
      {(!!r.wins?.length || !!r.slipped?.length) && (
        <button className="mt-1.5 text-[12px] text-faint hover:text-dim" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? "Hide wins and slips" : `${r.wins?.length ?? 0} wins · ${r.slipped?.length ?? 0} slipped ›`}
        </button>
      )}
      {open && <div className="mt-3 grid gap-4 sm:grid-cols-2">
        {!!r.wins?.length && (
          <div>
            <div className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-glow/80">Wins</div>
            <ul className="flex flex-col gap-1 text-[13px] text-dim">{r.wins.map((w, i) => <li key={i}>✓ {w}</li>)}</ul>
          </div>
        )}
        {!!r.slipped?.length && (
          <div>
            <div className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-warn/80">Slipped</div>
            <ul className="flex flex-col gap-1 text-[13px] text-dim">{r.slipped.map((s, i) => <li key={i}>· {s}</li>)}</ul>
          </div>
        )}
      </div>}
      {!!r.moves?.length && (
        <div className="mt-4">
          <div className="mb-2 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-faint">Three moves for next week</div>
          <div className="grid gap-2 md:grid-cols-3">
            {r.moves.map((m, i) => (
              <div key={i} className="flex flex-col rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
                <div className="text-[13.5px] font-medium leading-snug">{m.title}</div>
                <div className="mt-1 text-[12px] leading-snug text-dim"><span className="text-glow">First: </span>{m.first_action}</div>
                {m.due && <div className="mt-1 text-[11px] text-warn/90">due {m.due.slice(5)}</div>}
                <div className="mt-auto pt-2.5">
                  {m.status === "added"
                    ? <span className="text-[11.5px] text-glow">✓ on your plan</span>
                    : <button className="btn-primary px-3 py-1 text-xs" disabled={!!busy}
                        onClick={async () => { setBusy(`m${i}`); try { await post(`/api/review/moves/${i}`); await reload(); } finally { setBusy(""); } }}>
                        Add to plan
                      </button>}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
