import { useEffect, useState } from "react";
import { post } from "../api";
import { remainingLabel, STARTERS, surfaceFor, type MissionStatus } from "../missionModes";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

async function act(body: Record<string, unknown>) {
  return post<MissionStatus>("/api/mission-modes", body);
}

function useMission(version: number) {
  const feed = useData<MissionStatus>("/api/mission-modes", version, 8000);
  useEffect(() => {
    const on = () => void feed.reload();
    window.addEventListener("basil:mission", on);
    return () => window.removeEventListener("basil:mission", on);
  }, [feed.reload]);
  return feed;
}

/** Settings: Mission Modes stays off until this switch is turned on. */
export function MissionModesSetting({ version }: { version: number }) {
  const { data, reload } = useMission(version);
  const [busy, setBusy] = useState(false);
  const on = !!data?.enabled;
  const flip = async () => {
    setBusy(true);
    try {
      await act({ action: on ? "disable" : "enable" });
      toast(on ? "Mission Modes off" : "Mission Modes on", { tone: "done" });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't change Mission Modes", { tone: "warn" });
    } finally {
      setBusy(false);
      void reload();
    }
  };
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 py-3">
      <div className="min-w-0 flex-1">
        <div className="text-[13px] text-text">Mission Modes</div>
        <div className="text-[11.5px] text-faint">
          One reversible mission for the bulbs, speakerphone, PC HUD and phone. Off until you turn it on.
          Never touches locks, the garage, sending, spending or deleting.
        </div>
      </div>
      <button className="chip py-1 text-[12px]" disabled={busy} onClick={() => void flip()}>
        {on ? "Turn off" : "Turn on"}
      </button>
    </div>
  );
}

/** Today launcher: four starter missions, only after the feature is on and none is running. */
export function MissionLauncher({ basil, phone }: { basil: Basil; phone: boolean }) {
  const { data, reload } = useMission(basil.version);
  if (surfaceFor(data ?? null, phone) !== "idle") return null;
  const start = async (id: string) => {
    try {
      const out = await act({ action: "start", id });
      toast(out.text || "Mission started", { tone: "done" });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't start that mission", { tone: "warn" });
    }
    void reload();
  };
  return (
    <section className="deck-card p-4" aria-label="Mission Modes">
      <div className="deck-eyebrow">Mission Modes</div>
      <p className="mt-1 text-[12.5px] text-dim">One tap sets lights, the speakerphone, this HUD and the phone. Undo puts everything back.</p>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {(data?.missions ?? STARTERS).map((m) => (
          <button key={m.id} className="rounded-xl border border-white/[0.08] px-3 py-2 text-left hover:border-edge-strong"
            onClick={() => void start(m.id)}>
            <div className="text-[13.5px] font-medium">{m.name}</div>
            <div className="text-[11.5px] text-faint">{m.subtitle} · {m.minutes} min</div>
          </button>
        ))}
      </div>
    </section>
  );
}

/** PC HUD while a mission runs: timer/task, dossier, recovery, or countdown. */
export function MissionHud({ basil }: { basil: Basil }) {
  const { data, reload } = useMission(basil.version);
  const [note, setNote] = useState("");
  if (!data?.enabled || !data.active) return null;
  const run = async (body: Record<string, unknown>) => {
    try {
      const out = await act(body);
      toast(out.text || "Done", { tone: "done" });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Mission didn't update", { tone: "warn" });
    }
    void reload();
  };
  return (
    <section className="deck-card flex flex-col gap-3 p-5" aria-label={data.name || "Mission"}>
      <div className="deck-eyebrow">{data.subtitle || "Mission"}</div>
      <h2 className="text-[22px] font-semibold tracking-tight">{data.name}</h2>
      <p className="text-[15px] text-dim">{remainingLabel(data)}</p>
      {data.hud_view === "timer_task" && (
        <p className="text-[14px]">{data.task || "Deep build. One task, then the wrap-up cue at 10 minutes."}</p>
      )}
      {data.hud_view === "dossier" && data.dossier && (
        <div className="rounded-xl bg-white/[0.03] p-3 text-[13.5px] leading-snug">
          <div className="font-medium">{data.dossier.title}</div>
          {data.dossier.starts && <div className="text-dim">{data.dossier.starts}</div>}
          {!!data.dossier.who?.length && <div className="text-dim">With {data.dossier.who.join(", ")}</div>}
          <p className="mt-2 text-dim">{data.dossier.agenda || data.dossier.prep_line}</p>
        </div>
      )}
      {data.hud_view === "recovery" && (
        <p className="text-[14px] text-dim">Warm lights, work notices paused. Stretch, water, or put music on. Nothing urgent is hidden.</p>
      )}
      {data.hud_view === "countdown" && (
        <ul className="space-y-1 text-[13.5px]">
          {(data.milestones ?? []).map((m) => (
            <li key={m.label} className={m.reached ? "text-text" : "text-faint"}>
              {m.reached ? "●" : "○"} {m.label} · {m.minutes_left} min left
            </li>
          ))}
        </ul>
      )}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (note.trim()) { void run({ action: "note", text: note }); setNote(""); } }}>
        <input className="input flex-1" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder="Quick note" />
        <button className="chip" type="submit">Save</button>
      </form>
      <div className="flex flex-wrap gap-2">
        <button className="chip" onClick={() => void run({ action: data.paused ? "resume" : "pause" })}>{data.paused ? "Resume" : "Pause"}</button>
        <button className="chip" onClick={() => void run({ action: "extend", minutes: 10 })}>Extend 10 min</button>
        <button className="chip" onClick={() => void run({ action: "undo" })}>Undo · restore</button>
        <button className="btn" onClick={() => void run({ action: "exit" })}>End mission</button>
      </div>
    </section>
  );
}

/** Phone remote: pause / extend / quick note, plus the mission's own card. */
export function MissionRemote({ basil }: { basil: Basil }) {
  const { data, reload } = useMission(basil.version);
  const [note, setNote] = useState("");
  const face = surfaceFor(data ?? null, true);
  if (face !== "phone") return null;
  const run = async (body: Record<string, unknown>) => {
    try { await act(body); } catch (e) { toast(e instanceof Error ? e.message : "Mission didn't update", { tone: "warn" }); }
    void reload();
  };
  return (
    <section className="deck-card p-4" aria-label="Mission remote">
      <div className="deck-eyebrow">Phone remote</div>
      <p className="mt-1 text-[16px] font-medium">{remainingLabel(data ?? null)}</p>
      {data?.phone_card === "briefing" && data.dossier && (
        <p className="mt-2 text-[13px] text-dim">{data.dossier.prep_line}</p>
      )}
      {data?.phone_card === "recovery" && (
        <p className="mt-2 text-[13px] text-dim">Work notices are paused on this phone and the speakerphone.</p>
      )}
      {data?.phone_card === "milestones" && (
        <ul className="mt-2 space-y-1 text-[13px]">
          {(data.milestones ?? []).map((m) => (
            <li key={m.label} className={m.reached ? "text-text" : "text-faint"}>{m.reached ? "●" : "○"} {m.label}</li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="chip" onClick={() => void run({ action: data?.paused ? "resume" : "pause" })}>{data?.paused ? "Resume" : "Pause"}</button>
        <button className="chip" onClick={() => void run({ action: "extend", minutes: 10 })}>Extend</button>
        <button className="chip" onClick={() => void run({ action: "undo" })}>Undo</button>
      </div>
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (note.trim()) { void run({ action: "note", text: note }); setNote(""); } }}>
        <input className="input flex-1" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder="Quick note" />
        <button className="chip" type="submit">Note</button>
      </form>
    </section>
  );
}

/** Header chip on any page while a mission is running. */
export function MissionChip({ basil }: { basil: Basil }) {
  const { data, reload } = useMission(basil.version);
  if (!data?.enabled || !data.active) return null;
  return (
    <button className="chip chip-glow py-1" title="End this mission and restore the snapshot"
      onClick={async () => { await act({ action: "exit" }); void reload(); }}>
      {remainingLabel(data)}
    </button>
  );
}
