import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Hold = {
  id: string; kind: "mission" | "training" | "family"; title: string; why: string; date: string; label: string;
  minutes: number; start: string; state: "proposed" | "accepted" | "confirming" | "declined";
};
type Plan = {
  available: boolean; reason?: string; monday: string; range?: string; summary?: string; holds: Hold[];
  training?: { booked: number; target: number }; note?: string;
};

const KIND: Record<Hold["kind"], string> = { mission: "Mission", training: "Training", family: "Family" };
// the identity hue of each kind's bar (DESIGN.md "HUD 2.0"): goals basil, the body rose, home and family amber
const BAR: Record<Hold["kind"], string> = { mission: "bg-glow", training: "bg-rose", family: "bg-warm" };
const STATE: Record<Exclude<Hold["state"], "proposed">, [string, string]> = {
  confirming: ["Confirm to add", "text-glow"],
  accepted: ["Added", "text-glow"],
  declined: ["Declined", "text-faint"],
};

/** "Basil, plan my week" as an agenda (Calisteniapp's weekly schedule): a date block per day, each proposed hold one
 *  line with its kind's color bar and its time, a tick or a cross on the right, the data behind it on tap. A yes
 *  still goes through the calendar confirmation. */
export default function WeekPlanCard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<{ plan: Plan | null }>("/api/weekplan", basil.version, 30 * 60000);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const act = async (path: string, body: object) => {
    setBusy(true);
    try {
      const out = await post<{ plan: Plan }>(path, body);
      if (out?.plan?.note) toast(out.plan.note);
      await reload();
    } catch (e) { toast((e as Error).message || "Couldn't do that", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  if (!data) return null;
  const p = data.plan;
  if (!p || !p.available) {
    return (
      <section className="deck-card flex items-center justify-between gap-3 p-4" aria-label="Plan my week">
        <div className="min-w-0">
          <TileHead icon="calendar" hue="sky" title="Plan my week" />
          <p className="mt-2 text-[13px] text-dim">{p?.reason ?? "Missions, training and family laid into your free time. Nothing is booked without your yes."}</p>
        </div>
        <button className="btn shrink-0" disabled={busy} onClick={() => void act("/api/weekplan", {})}>Plan it</button>
      </section>
    );
  }
  // the server drops passed holds too; this covers a screen still showing an answer from earlier
  const holds = p.holds.filter((h) => h.state !== "proposed" || !(Date.parse(h.start) < Date.now()));
  const open = holds.filter((h) => h.state === "proposed");
  const days: [string, Hold[]][] = [];
  for (const h of holds) {
    const g = days.find(([d]) => d === h.date);
    if (g) g[1].push(h); else days.push([h.date, [h]]);
  }
  return (
    <section className="deck-card p-4" aria-label="Plan my week">
      <TileHead icon="calendar" hue="sky" title="Plan my week">
        <span className="text-[12px] text-faint">{p.range}</span>
      </TileHead>
      {p.summary && (
        <p className={`mt-2.5 text-[13.5px] leading-relaxed text-dim ${more ? "" : "line-clamp-2"}`} onClick={() => setMore((x) => !x)}
          title={more ? undefined : p.summary}>{p.summary}</p>
      )}
      {days.length > 0 && (
        <ol className="mt-3 flex flex-col gap-3">
          {days.map(([date, holds]) => {
            const d = new Date(`${date}T12:00`);
            return (
              <li key={date} className="flex gap-3">
                {/* the date block */}
                <span className="flex w-11 shrink-0 flex-col items-center rounded-xl bg-white/[0.04] py-1.5">
                  <span className="text-[10.5px] font-semibold uppercase text-faint">{d.toLocaleDateString("en-US", { weekday: "short" })}</span>
                  <span className="num text-[17px] leading-tight">{d.getDate()}</span>
                </span>
                <ul className="flex min-w-0 flex-1 flex-col gap-1.5">
                  {holds.map((h) => {
                    const time = h.label.split(", ").slice(1).join(", ") || h.label;
                    return (
                      <li key={h.id} className="rounded-xl bg-white/[0.03]">
                        <div className="flex items-center gap-2.5 py-2 pl-2 pr-1.5">
                          <span className={`w-1 self-stretch rounded-full ${BAR[h.kind]} ${h.state === "declined" ? "opacity-30" : ""}`} aria-hidden="true" />
                          <button className="min-w-0 flex-1 text-left" onClick={() => setWhy(why === h.id ? null : h.id)} aria-expanded={why === h.id}
                            title={`${KIND[h.kind]}: ${h.why}`}>
                            <span className={`block truncate text-[14px] font-medium ${h.state === "declined" ? "text-faint line-through" : ""}`}>{h.title}</span>
                            <span className="block truncate text-[12px] text-faint">{KIND[h.kind]} · {time}</span>
                          </button>
                          {h.state === "proposed" ? (
                            <span className="flex shrink-0 gap-1">
                              <button className="grid h-8 w-8 place-items-center rounded-full bg-glow/[0.16] text-[14px] font-bold text-glow transition-[transform,background-color] duration-150 hover:bg-glow/25 active:scale-[0.97] disabled:opacity-40"
                                disabled={busy} aria-label={`Yes: ${h.title}, ${h.label}`}
                                onClick={() => void act(`/api/weekplan/holds/${encodeURIComponent(h.id)}`, { yes: true })}>✓</button>
                              <button className="grid h-8 w-8 place-items-center rounded-full bg-white/[0.06] text-faint transition-transform duration-150 hover:text-text active:scale-[0.97] disabled:opacity-40"
                                disabled={busy} aria-label={`No: ${h.title}`}
                                onClick={() => void act(`/api/weekplan/holds/${encodeURIComponent(h.id)}`, { yes: false })}>
                                <Icon name="close" size={13} />
                              </button>
                            </span>
                          ) : <span className={`shrink-0 pr-1.5 text-[12px] font-medium ${STATE[h.state][1]}`}>{STATE[h.state][0]}</span>}
                        </div>
                        {why === h.id && <p className="px-4 pb-2.5 text-[12.5px] leading-relaxed text-dim animate-rise">{h.why}</p>}
                      </li>
                    );
                  })}
                </ul>
              </li>
            );
          })}
        </ol>
      )}
      <div className="mt-3.5 flex flex-wrap items-center gap-2">
        {open.length > 1 && (
          <button className="btn-primary py-2" disabled={busy} onClick={() => void act("/api/weekplan/holds/all", { yes: true })}>Yes to all {open.length}</button>
        )}
        <button className="btn-ghost text-[12.5px]" disabled={busy} onClick={() => void act("/api/weekplan", {})}>Re-plan from the latest calendar</button>
      </div>
    </section>
  );
}
