import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import SoundMap from "./SoundMap";
import { useData } from "./useData";
import ServiceMap from "./ServiceMap";
import Sparkline, { useTrends } from "./Sparkline";
import { EMPTY } from "../empty";
import Fresh from "./Fresh";
import { usePref } from "../prefs";
import { play } from "../sounds";
import InstallButton from "./InstallButton";
import BesideSettings from "./BesideSettings";
import PcControl from "./PcControl";
import PhoneApp from "./PhoneApp";
import BrainChoice from "./BrainChoice";
import SecurityCard from "./SecurityCard";
import DeviceKeysCard from "./DeviceKeysCard";
import LocalModelPicker from "./LocalModelPicker";
import OutboundCard from "./OutboundCard";
import PrivacyCard from "./PrivacyCard";
import { subsystemRows, systemsVerdict, type Verdict } from "../systems";

type Vitals = {
  cpu: { now: number | null; history: number[]; cores: number | null };
  memory: { percent?: number; used_gb?: number; total_gb?: number; history: number[] };
  disk: { percent: number; free_gb: number };
  battery?: { percent: number; plugged: boolean; charging: boolean; minutes_left: number | null } | null;
  uptime_min: number;
  spend_today: { cost?: number; calls?: number };
  subsystems: { name: string; ok: boolean; detail: string; error?: string }[];
  holds?: { count: number; worst_ms: number; where: string } | null;
};

/** A JARVIS-style arc gauge: 270° sweep, value arc on a faint track, number in the middle. */
function Gauge({ label, value, sub, warnAt = 80, warnBelow }: {
  label: string; value: number | null | undefined; sub: string; warnAt?: number; warnBelow?: number;
}) {
  const v = Math.max(0, Math.min(100, value ?? 0));
  const r = 30, c = 2 * Math.PI * r, sweep = 0.75;
  const warn = warnBelow != null ? v <= warnBelow : v >= warnAt;  // a battery is in trouble when it's low
  const color = warn ? "var(--color-warn)" : "var(--color-glow)";
  return (
    <div className="flex flex-col items-center">
      <svg width="84" height="84" viewBox="0 0 84 84" aria-label={`${label} ${Math.round(v)}%`}>
        <g transform="rotate(135 42 42)">
          <circle cx="42" cy="42" r={r} fill="none" stroke="rgba(255,255,255,0.07)" strokeWidth="6" strokeLinecap="round"
            strokeDasharray={`${c * sweep} ${c}`} />
          <circle cx="42" cy="42" r={r} fill="none" stroke={color} strokeWidth="6" strokeLinecap="round"
            strokeDasharray={`${c * sweep * (v / 100)} ${c}`} className="transition-[stroke-dasharray] duration-700"
             />
        </g>
        <text x="42" y="46" textAnchor="middle" className="fill-current font-mono text-[15px]">{value == null ? "—" : Math.round(v)}</text>
      </svg>
      <div className="-mt-2 text-[12px] font-semibold text-dim">{label}</div>
      <div className="text-[10.5px] text-faint">{sub}</div>
    </div>
  );
}

const batteryLeft = (min: number) => (min >= 60 ? `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} m` : `${min} min`);

function Spark({ data, label }: { data: number[]; label: string }) {
  if (data.length < 2) return <div className="h-10 text-[11px] text-faint">collecting…</div>;
  const w = 220, h = 40;
  const pts = data.map((v, i) => `${(i / (data.length - 1)) * w},${h - (Math.min(100, v) / 100) * (h - 4) - 2}`).join(" ");
  return (
    <div>
      <div className="mb-1 flex justify-between text-[10.5px] text-faint"><span>{label}</span><span>last {Math.round((data.length * 5) / 60)} min</span></div>
      <svg viewBox={`0 0 ${w} ${h}`} className="h-10 w-full" preserveAspectRatio="none" aria-hidden="true">
        <polygon points={`0,${h} ${pts} ${w},${h}`} fill="var(--color-glow)" opacity=".12" />
        <polyline points={pts} fill="none" stroke="var(--color-glow)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
  );
}

type Check = { key: string; label: string; status: "ok" | "warn" | "bad" | "fixed"; detail: string; fixed: string };
type Report = { at: string; status: "ok" | "warn" | "bad"; summary: string; checks: Check[] };
const TONE: Record<Check["status"], string> = { ok: "bg-glow", warn: "bg-warn", bad: "bg-bad", fixed: "bg-sky" };

type BootCheck = { key: string; label: string; status: "ok" | "fail" | "off"; detail: string };
type Boot = { at: string; status: "ok" | "bad"; summary: string; checks: BootCheck[] };
const BOOT_TONE: Record<BootCheck["status"], string> = { ok: "bg-glow", fail: "bg-bad", off: "bg-white/25" };

/** What boot found: each outside piece tried once for real (OK, FAIL with the reason, or off). */
function StartupStrip({ boot, onRun, busy }: { boot: Boot | null | undefined; onRun: () => void; busy: boolean }) {
  return (
    <div className="mb-4">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">At startup</span>
        <span className="ml-auto font-mono text-[11px] text-faint">
          {boot ? new Date(boot.at).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : "runs 20 s after boot"}
        </span>
        <button className="chip py-0.5 text-[11px]" disabled={busy} onClick={onRun}>{busy ? "trying…" : "try again"}</button>
      </div>
      {boot && (
        <>
          <p className={`mt-1.5 text-[12.5px] ${boot.status === "ok" ? "text-glow" : "text-bad"}`}>{boot.summary}</p>
          <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-faint">
            {boot.checks.map((c) => (
              <li key={c.key} className={`flex items-center gap-1.5 ${c.status === "fail" ? "text-bad" : ""}`} title={c.detail}>
                <span className={`dot ${BOOT_TONE[c.status]}`} />{c.label}{c.status === "fail" ? `: ${c.detail}` : ""}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** Basil's own 4 AM check of himself: one line, the checks underneath, and "check now". */
function SelfCheckStrip({ version }: { version: number }) {
  const { data, reload } = useData<{ report: Report | null; startup?: Boot | null }>("/api/selfcheck", version, 10 * 60000);
  const [busy, setBusy] = useState(false);
  const [booting, setBooting] = useState(false);
  const r = data?.report;
  const run = () => { setBusy(true); void post("/api/selfcheck/run").then(() => reload()).finally(() => setBusy(false)); };
  const retry = () => { setBooting(true); void post("/api/startupcheck/run").then(() => reload()).finally(() => setBooting(false)); };
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <StartupStrip boot={data?.startup} onRun={retry} busy={booting} />
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Overnight self-check</span>
        <span className="ml-auto font-mono text-[11px] text-faint">
          {r ? new Date(r.at).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : "first run at 4 AM"}
        </span>
        <button className="chip py-0.5 text-[11px]" disabled={busy} onClick={run}>{busy ? "checking…" : "check now"}</button>
      </div>
      {r && (
        <>
          <p className={`mt-1.5 text-[12.5px] ${r.status === "ok" ? "text-glow" : r.status === "warn" ? "text-warn" : "text-bad"}`}>{r.summary}</p>
          <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-faint">
            {r.checks.map((c) => (
              <li key={c.key} className="flex items-center gap-1.5" title={c.fixed ? `${c.detail} · ${c.fixed}` : c.detail}>
                <span className={`dot ${TONE[c.status]}`} />{c.label}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** How fast Basil talks, for every voice he has ("talk faster" / "slow down" by voice does the same). */
function SpeakingSpeed() {
  const { data, reload } = useData<{ voice_speed?: number; voice_speed_max?: number }>("/api/state", 0, 0);
  const now = data?.voice_speed ?? 1.2;
  const pick = async (speed: number) => {
    try { await post("/api/voice/speed", { speed }); } catch { /* the chips just stay as they were */ }
    void reload();
  };
  return (
    <>
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[12.5px]">
        <span className="mr-1 text-dim">Speaking speed</span>
        {[1.0, 1.2, 1.35, 1.5].filter((s) => s <= (data?.voice_speed_max ?? 1.6)).map((s) => (
          <button key={s} className={`chip py-0.5 text-[11.5px] ${Math.abs(now - s) < 0.04 ? "chip-glow" : ""}`}
            aria-pressed={Math.abs(now - s) < 0.04} onClick={() => void pick(s)}>{s === 1 ? "1× natural" : `${s}×`}</button>
        ))}
      </div>
      <VoiceTiming />
    </>
  );
}

type Timing = { turns: number; median_ms: Record<string, number>; p95_ms?: Record<string, number>; slowest: string; line: string };

/** Where voice turns spend their time, measured on every phone turn: hearing, thinking, talking. */
function VoiceTiming() {
  const { data } = useData<Timing>("/api/voice/latency", 0, 5 * 60000);
  if (!data) return null;
  const stages = ["hearing", "thinking", "talking"].filter((s) => data.median_ms[s] != null);
  const max = Math.max(1, ...stages.map((s) => data.median_ms[s]));
  return (
    <div className="mt-2 text-[12px]">
      {data.turns > 0 && (
        <div className="flex max-w-sm flex-col gap-1" aria-label="Median time per voice step">
          {stages.map((s) => (
            <div key={s} className="flex items-center gap-2">
              <span className={`w-16 ${s === data.slowest ? "text-warn" : "text-dim"}`}>{s}</span>
              <span className="h-1.5 rounded-full bg-glow/50" style={{ width: `${Math.max(4, (data.median_ms[s] / max) * 160)}px` }} />
              <span className="font-mono text-faint">{(data.median_ms[s] / 1000).toFixed(1)} s</span>
              {data.p95_ms?.[s] != null && <span className="font-mono text-faint" title="95 turns in 100 are this fast or faster">slow {(data.p95_ms[s] / 1000).toFixed(1)} s</span>}
            </div>
          ))}
        </div>
      )}
      <p className="mt-1 text-[11.5px] text-faint">{data.line}</p>
    </div>
  );
}

/** Switches that belong to this screen alone (this phone, this wall tablet), saved on the device. */
function ScreenPrefs() {
  const [daylight, setDaylight] = usePref("daylight");
  const [sounds, setSounds] = usePref("sounds");
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <span className="deck-eyebrow">System settings</span>
      <div className="mt-2 flex flex-wrap items-center gap-3 text-[12.5px] text-dim">
        <InstallButton variant="row" />
      </div>
      <PhoneApp />
      <SpeakingSpeed />
      <div className="mt-2.5 flex flex-wrap gap-x-8 gap-y-3 text-[13px]">
        <label className="flex items-start gap-3">
          <button className="switch mt-0.5 shrink-0" role="switch" aria-checked={daylight} data-on={daylight} aria-label="Daylight tint"
            onClick={() => setDaylight(!daylight)} />
          <span>
            Daylight tint
            <span className="block text-[11.5px] text-faint">The accent cools in the morning, warms toward sunset, goes deep red after 11 PM</span>
          </span>
        </label>
        <label className="flex items-start gap-3">
          <button className="switch mt-0.5 shrink-0" role="switch" aria-checked={sounds} data-on={sounds} aria-label="UI sounds"
            onClick={() => { setSounds(!sounds); if (!sounds) window.setTimeout(() => play("confirm"), 50); }} />
          <span>
            UI sounds
            <span className="block text-[11.5px] text-faint">Soft tones for sent, done, heads-up and errors; silent in quiet hours</span>
          </span>
        </label>
      </div>
    </div>
  );
}

/** Systems: the PC Basil runs on and the state of each of Basil's subsystems. */
export default function Systems({ basil }: { basil: Basil }) {
  const { data } = useData<Vitals>("/api/vitals", basil.version, 10000);
  const errs = useData<{ today: number; recent: { at: string; message: string; detail: string }[]; log: boolean }>(
    "/api/errors", basil.version, 60000);
  const trends = useTrends(basil.version);
  const [allParts, setAllParts] = useState(false);
  const [allErrs, setAllErrs] = useState(false);
  if (!data) return null;
  const up = data.uptime_min < 90 ? `${Math.round(data.uptime_min)}m` : `${(data.uptime_min / 60).toFixed(1)}h`;
  const verdict = systemsVerdict(data.subsystems, errs.data?.today ?? 0);
  const parts = subsystemRows(data.subsystems, allParts);
  const errList = errs.data?.recent ?? [];
  const errShown = allErrs ? errList : errList.slice(0, 3);
  return (
    <div className="deck-card hud-corners p-5">
      <div className="mb-4 flex items-center gap-4">
        <HealthRing ok={verdict.ok} total={verdict.total} tone={verdict.tone} />
        <div className="min-w-0">
          <div className={`deck-display text-[22px] leading-tight ${VERDICT_TONE[verdict.tone]}`}>{verdict.word}</div>
          {verdict.line && <div className="mt-0.5 truncate text-[13px] text-dim">{verdict.line}</div>}
        </div>
      </div>
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Systems</span>
        <span className="ml-auto flex items-center gap-2 font-mono text-[11px] text-faint">
          up {up}{data.spend_today.cost != null ? ` · $${data.spend_today.cost.toFixed(2)} today` : ""}
          <Sparkline values={trends?.spend} color="var(--color-warm)" label="Claude spend per day" />
        </span>
      </div>
      {trends?.spend_cap && (
        <p className={`mt-1 text-right text-[11.5px] ${trends.spend_cap.would_pause_days ? "text-warn" : "text-faint"}`}
          title={`The cap is the DAILY_BUDGET_USD line in .env; it only pauses ${NAME}'s own background thinking, never his answers to you`}>
          {trends.spend_cap.note}
        </p>
      )}
      <div className="mt-4 grid gap-5 md:grid-cols-[auto_1fr_1fr]">
        <div className="flex flex-wrap justify-around gap-2 md:justify-start">
          <Gauge label="CPU" value={data.cpu.now} sub={`${data.cpu.cores ?? "?"} cores`} />
          <Gauge label="Memory" value={data.memory.percent} sub={data.memory.used_gb != null ? `${data.memory.used_gb}/${data.memory.total_gb} GB` : ""} />
          <Gauge label="Disk" value={data.disk.percent} sub={`${data.disk.free_gb} GB free`} warnAt={90} />
          {data.battery && (
            <Gauge label="Battery" value={data.battery.percent} warnBelow={25}
              sub={data.battery.plugged ? (data.battery.charging ? "charging" : "plugged in")
                : data.battery.minutes_left ? `on battery · ${batteryLeft(data.battery.minutes_left)}` : "on battery"} />
          )}
        </div>
        <div className="flex flex-col justify-center gap-3">
          <Spark data={data.cpu.history} label="CPU" />
          <Spark data={data.memory.history} label="Memory" />
        </div>
        <div className="self-center">
          <ul className="grid grid-cols-1 gap-1.5 text-[12.5px] sm:grid-cols-2 md:grid-cols-1">
            {parts.shown.map((s) => (
              <li key={s.name} className="flex items-center gap-2" title={s.error || s.detail}>
                <span className={`dot ${s.ok ? "bg-glow" : "bg-warn"}`} />
                <span className="w-[86px] shrink-0 text-dim">{s.name}</span>
                <span className={`truncate ${s.ok ? "text-faint" : "text-warn"}`}>{s.error ? s.error : s.detail}</span>
              </li>
            ))}
          </ul>
          {(parts.hidden > 0 || allParts) && (
            <button className="mt-1.5 text-[11.5px] text-faint hover:text-dim" aria-expanded={allParts} onClick={() => setAllParts((o) => !o)}>
              {allParts ? "Less" : `More (${parts.hidden} healthy)`}
            </button>
          )}
        </div>
      </div>
      {!!data.holds?.count && (
        <p className="mt-3 truncate font-mono text-[11px] text-faint" title={data.holds.where}>
          Loop pauses {data.holds.count} since start · longest {data.holds.worst_ms} ms · {data.holds.where}
        </p>
      )}
      <ServiceMap basil={basil} />
      <SoundMap version={basil.version} />
      <SelfCheckStrip version={basil.version} />
      <ScreenPrefs />
      <BrainChoice version={basil.version} />
      <LocalModelPicker version={basil.version} />
      <PcControl version={basil.version} />
      <BesideSettings version={basil.version} />
      {errs.data?.log && (
        <div className="mt-5 border-t border-white/[0.06] pt-4">
          <div className="flex items-center gap-2">
            <span className="deck-eyebrow">Recent errors</span>
            <Fresh at={errs.updatedAt} error={errs.error} />
            <span className={`ml-auto text-[11.5px] ${errs.data.today ? "text-warn" : "text-glow"}`}>
              {errs.data.today ? `${errs.data.today} today` : "none today"}
            </span>
          </div>
          {errs.data.recent.length === 0 && <p className="mt-2 text-xs text-faint">{EMPTY.errors()}</p>}
          <ul className="mt-2 space-y-2">
            {errShown.map((e, i) => (
              <li key={i} className="text-[12px] leading-snug">
                <span className="font-mono text-[11px] text-faint">{e.at.slice(5, 16).replace("T", " ")}</span>{" "}
                <span className="text-dim">{e.message}</span>
                {e.detail && <span className="block truncate text-[11px] text-warn/80" title={e.detail}>{e.detail}</span>}
              </li>
            ))}
          </ul>
          {(errList.length > 3) && (
            <button className="mt-1.5 text-[11.5px] text-faint hover:text-dim" aria-expanded={allErrs} onClick={() => setAllErrs((o) => !o)}>
              {allErrs ? "Less" : `More (${errList.length - 3})`}
            </button>
          )}
        </div>
      )}
      <SecurityCard version={basil.version} />
      <DeviceKeysCard version={basil.version} />
      <PrivacyCard version={basil.version} />
      <OutboundCard version={basil.version} />
      <GateTrail version={basil.version} />
    </div>
  );
}

type GateEvent = { ts: number; event: string; action_id: string; kind: string; description: string; source: string; reason: string };
const GATE_TONE: Record<string, string> = { confirmed: "text-glow", refused: "text-warn", requested: "text-dim", cancelled: "text-faint", expired: "text-faint" };

/** Security: every unlock/open request in the last 30 days and what happened to it (who asked, who confirmed,
 * why one was refused). Read-only. */
function GateTrail({ version }: { version: number }) {
  const g = useData<{ events: GateEvent[]; summary: Record<string, number> }>("/api/security/gate-log?days=30", version, 5 * 60000);
  const [all, setAll] = useState(false);
  if (!g.data) return null;
  const s = g.data.summary;
  const events = g.data.events.slice(0, all ? 12 : 4);
  const more = Math.min(12, g.data.events.length) - 4;
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="deck-eyebrow">Security · unlock &amp; open</span>
        <Fresh at={g.updatedAt} error={g.error} />
        <span className="ml-auto text-[11.5px] text-faint">
          30 days: {s.requested ?? 0} asked · {s.confirmed ?? 0} confirmed · <span className={s.refused ? "text-warn" : ""}>{s.refused ?? 0} refused</span>
        </span>
      </div>
      {g.data.events.length === 0 && <p className="mt-2 text-xs text-faint">No unlock or open requests in 30 days.</p>}
      <ul className="mt-2 space-y-1.5">
        {events.map((e, i) => (
          <li key={i} className="flex flex-wrap items-baseline gap-x-2 text-[12px] leading-snug">
            <span className="font-mono text-[11px] text-faint">{new Date(e.ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</span>
            <span className={`w-[70px] shrink-0 ${GATE_TONE[e.event] ?? "text-dim"}`}>{e.event}</span>
            <span className="min-w-0 flex-1 truncate text-dim">{e.description || e.kind || e.action_id}</span>
            {(e.source || e.reason) && <span className="text-[11px] text-faint">{[e.source, e.reason].filter(Boolean).join(" · ")}</span>}
          </li>
        ))}
      </ul>
      {more > 0 && (
        <button className="mt-1.5 text-[11.5px] text-faint hover:text-dim" aria-expanded={all} onClick={() => setAll((o) => !o)}>
          {all ? "Less" : `More (${more})`}
        </button>
      )}
    </div>
  );
}

const VERDICT_TONE: Record<Verdict["tone"], string> = { glow: "text-glow", warn: "text-warn", bad: "text-bad" };

/** The hero ring: healthy parts out of all of them. */
function HealthRing({ ok, total, tone }: { ok: number; total: number; tone: Verdict["tone"] }) {
  const r = 22, c = 2 * Math.PI * r;
  const frac = total ? ok / total : 0;
  const color = tone === "glow" ? "var(--color-glow)" : tone === "warn" ? "var(--color-warn)" : "var(--color-bad)";
  return (
    <svg width="56" height="56" viewBox="0 0 56 56" className="shrink-0" aria-label={`${ok} of ${total} parts healthy`}>
      <circle cx="28" cy="28" r={r} fill="none" stroke="rgba(255,255,255,0.07)" strokeWidth="5" />
      <circle cx="28" cy="28" r={r} fill="none" stroke={color} strokeWidth="5" strokeLinecap="round"
        strokeDasharray={`${c * frac} ${c}`} transform="rotate(-90 28 28)" className="transition-[stroke-dasharray] duration-700" />
      <text x="28" y="32" textAnchor="middle" className="fill-current font-mono text-[12px]">{total ? `${ok}/${total}` : "—"}</text>
    </svg>
  );
}
