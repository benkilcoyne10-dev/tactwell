import { NAME } from "../brand";
import { md } from "../clock";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { EMPTY } from "../empty";
import Fresh from "./Fresh";
import Ring from "./Ring";
import { TileHead } from "./Tile";
import { cycleLeft, ringDays, upkeepTiles } from "../upkeep";

const TONE: Record<string, string> = { warn: "text-warn", warm: "text-warm", glow: "text-glow", faint: "text-faint" };

type Job = { key: string; label: string; every_days: number; choices: number[]; last: string; next: string;
  days_left: number | null; status: "overdue" | "soon" | "ok" | "not_started"; detail?: string };

const fmt = (d: string) => md(`${d}T12:00:00`);
const every = (d: number) => (d % 365 === 0 ? `${d / 365} yr` : d % 30 === 0 || d === 91 || d === 182 ? `${Math.round(d / 30)} mo` : `${d} d`);

/** Maple Ave upkeep: each job counts from the day you actually did it. Unlogged jobs just wait for a first tap. */
export default function Upkeep({ basil }: { basil: Basil }) {
  const { data, reload, updatedAt, error } = useData<{ jobs: Job[] }>("/api/house/maintenance", basil.version);
  const [busy, setBusy] = useState("");
  const send = async (j: Job, body: Record<string, unknown>, said?: string) => {
    setBusy(j.key);
    try { await post(`/api/house/maintenance/${j.key}`, body); if (said) toast(said, { icon: "home", tone: "done" }); await reload(); }
    catch (e) { toast((e as Error).message || "That didn't go through", { tone: "warn" }); }
    finally { setBusy(""); }
  };
  const tiles = upkeepTiles(data?.jobs);
  const allNew = !!data?.jobs.length && data.jobs.every((j) => j.status === "not_started");
  return (
    <div className="space-y-3">
      {tiles.length > 0 && !allNew && (
        <div className="grid grid-cols-3 gap-2">
          {tiles.slice(0, 3).map((t) => (
            <div key={t.status} className="deck-card px-3.5 py-3">
              <div className={`num text-[28px] leading-none ${TONE[t.tone]}`}>{t.n}</div>
              <div className="mt-1 truncate text-[12px] text-faint">{t.word}</div>
            </div>
          ))}
        </div>
      )}
    <div className="deck-card p-5">
      <TileHead icon="home" hue="amber" title="Upkeep"><Fresh at={updatedAt} error={error} /></TileHead>
      {allNew && <p className="mt-2 text-[12.5px] text-dim">Tap "did it" once and {NAME} counts from that day.</p>}
      <ul className="mt-3 flex flex-col">
        {data && data.jobs.length === 0 && <li className="text-sm text-dim">{EMPTY.upkeep()}</li>}
        {(data?.jobs ?? []).map((j) => (
          <li key={j.key} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-white/5 py-2.5 last:border-0">
            {cycleLeft(j) == null
              ? <span className="grid h-[38px] w-[38px] shrink-0 place-items-center rounded-full border-[3.5px] border-white/10 text-[10.5px] text-faint" aria-hidden="true">–</span>
              : <Ring value={cycleLeft(j)!} max={1} size={38} stroke={3.5}
                  color={j.status === "overdue" ? "var(--color-warn)" : j.status === "soon" ? "var(--color-warm)" : "var(--color-glow)"}
                  label={`${j.label}: ${ringDays(j)}`}>
                  <span className="text-[10.5px] tabular-nums text-dim">{ringDays(j)}</span>
                </Ring>}
            <span className="min-w-0 flex-1">
              <span className="line-clamp-2 text-[14px] leading-snug" title={j.label}>{j.label}{j.detail && <span className="text-[12px] text-faint"> · {j.detail}</span>}</span>
              <span className={`block text-[11.5px] ${j.status === "overdue" ? "text-warn" : j.status === "soon" ? "text-warm" : "text-faint"}`}>
                {j.status === "not_started" ? "not logged yet"
                  : `last ${fmt(j.last)} · ${j.days_left! < 0 ? `${-j.days_left!} d past date` : j.days_left === 0 ? "due today" : `next ${fmt(j.next)}`}`}
              </span>
            </span>
            {j.choices.length > 1 ? (
              <select value={j.every_days} disabled={busy === j.key} aria-label={`How often: ${j.label}`}
                onChange={(e) => void send(j, { every_days: Number(e.target.value) })}
                className="rounded-lg border border-edge bg-transparent px-1.5 py-1 text-[11.5px] text-dim">
                {[...new Set([...j.choices, j.every_days])].sort((a, b) => a - b).map((c) => <option key={c} value={c}>every {every(c)}</option>)}
              </select>
            ) : <span className="text-[11.5px] text-faint">every {every(j.every_days)}</span>}
            <button className={`${j.status === "overdue" || j.status === "soon" ? "btn-primary" : "btn"} px-3 py-1 text-[12px]`} disabled={busy === j.key}
              onClick={() => void send(j, { done: true }, `${j.label}: logged today`)}>did it</button>
          </li>
        ))}
      </ul>
    </div>
    </div>
  );
}
