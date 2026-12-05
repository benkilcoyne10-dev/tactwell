import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import { brainFallbackNote, evalIsFor, localOnly } from "../brainnote";
import { numberFrom } from "../reviewActions";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Mind = "claude" | "local";
type BrainState = {
  mode: Mind;
  background?: Mind;
  claude_fallback?: boolean;
  haiku_jobs?: boolean;
  claude: boolean;
  local: { configured: boolean; ready: boolean; model?: string; error?: string; turns?: number; avg_ms?: number | null };
  backup: { ready: boolean; model?: string };
  governor?: { month: string; total: number; line: string; over: string[]; features: { purpose: string; cost: number; budget: number | null; over: boolean }[] };
  jobs?: { days: number; cost: number; local_share: number; jobs: { purpose: string; runs: number; local: number; claude: number; cost: number }[] };
};

const JOB_NAMES: Record<string, string> = { rewind: "Rewind diary", war_council: "War council" };
const jobName = (p: string) => JOB_NAMES[p] ?? p.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const usd = (n: number) => (n === 0 ? "$0" : n < 0.01 ? "<$0.01" : `$${n.toFixed(2)}`);

/** The user's monthly budget for one feature; past it, that feature's background jobs fall back to the local brain. */
function BudgetForm({ features, onSaved }: { features: string[]; onSaved: () => void }) {
  const [purpose, setPurpose] = useState("");
  const [amount, setAmount] = useState("");
  if (!features.length) return null;
  const pick = purpose || features[0];
  const save = async (clear = false) => {
    const budget = clear ? null : numberFrom(amount);
    // null means "remove the budget" to the server, so a mistyped amount must never get there
    if (!clear && budget === null) { toast("Type the budget as a number, like 20. Nothing changed.", { tone: "warn" }); return; }
    try {
      await post("/api/governor", { purpose: pick, budget });
      setAmount("");
      onSaved();
    } catch (e) { toast((e as Error).message || "Couldn't save that budget", { tone: "warn" }); }
  };
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[12px]">
      <select className="input w-auto py-1 text-[12px]" value={pick} onChange={(e) => setPurpose(e.target.value)}
        aria-label="Feature">
        {features.map((f) => <option key={f} value={f}>{jobName(f)}</option>)}
      </select>
      <input className="input w-20 py-1 text-[12px]" inputMode="decimal" placeholder="$ / month" value={amount}
        aria-label="Monthly budget in dollars" onChange={(e) => setAmount(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && amount) void save(); }} />
      <button className="btn" disabled={!amount} onClick={() => void save()}>Set budget</button>
      <button className="btn-ghost text-faint" onClick={() => void save(true)}>Clear</button>
    </div>
  );
}

function Pick({ label, current, localReady, onPick }: {
  label: string; current: Mind; localReady: boolean; onPick: (m: Mind) => void;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {(["claude", "local"] as const).map((m) => (
        <button key={m} data-active={current === m} aria-pressed={current === m}
          disabled={m === "local" && !localReady && current !== "local"}
          className="disabled:opacity-40" onClick={() => onPick(m)}>
          {m === "claude" ? "Claude" : "Local"}
        </button>
      ))}
    </div>
  );
}

type Eval = {
  running: boolean;
  last: null | { ran: boolean; reason?: string; model: string; at: string; n?: number; passed?: number;
    local_ms?: number | null; claude_ms?: number | null; ready?: boolean; verdict?: string; skipped_tools?: number };
};

/** The local quality gate: the local model graded on the user's real questions against Claude's actual replies, so
 *  picking Local is a decision with data. Free (Claude's answers come from the history), slow on the laptop. */
function QualityGate({ version, localReady, model }: { version: number; localReady: boolean; model?: string }) {
  const { data, reload } = useData<Eval>("/api/localeval", version, 60000);
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const l = data.last;
  const run = async () => {
    setBusy(true);
    try { await post("/api/localeval"); toast("Local eval started: it runs in the background, free."); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't start it", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const s = (ms?: number | null) => (ms == null ? "?" : `${(ms / 1000).toFixed(1)} s`);
  const other = l && !evalIsFor(l.model, model); // graded before a model switch: say whose result this was
  const line = other ? `${model} hasn't been graded yet. The last run graded ${l.model}.`
    : !l ? "Not run yet: grades the local model on your real questions against Claude's replies."
    : !l.ran ? `Last try ${l.at.slice(5, 16).replace("T", " ")}: ${l.reason}.`
    : `${l.passed} of ${l.n} agree with Claude · median ${s(l.local_ms)}${l.claude_ms != null ? ` vs ${s(l.claude_ms)}` : ""} · ${l.verdict}`;
  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[12px]">
      <span className={`min-w-0 flex-1 ${l?.ready && !other ? "text-glow" : "text-dim"}`}>
        <span className="text-faint">Quality gate · </span>{data.running ? "running now…" : line}
      </span>
      <button className="btn" disabled={busy || data.running || !localReady} onClick={() => void run()}>
        {l ? "Run again" : "Run eval"}
      </button>
    </div>
  );
}

/** Which mind goes first, for the user's own conversations and for background jobs: Claude, or the local model on
 *  Basil's own hardware (independent of Claude). */
export default function BrainChoice({ version }: { version: number }) {
  const { data, reload } = useData<BrainState>("/api/brain", version, 60000);
  if (!data) return null;
  const set = async (body: { mode?: Mind; background?: Mind }) => {
    try { await post("/api/brain", body); } catch { /* stays as it was */ }
    void reload();
  };
  const local = data.local;
  const background = data.background ?? "claude";
  const secs = local.avg_ms ? Math.round(local.avg_ms / 1000) : null;
  const localLine = !local.configured ? "No local model set up."
    : local.ready ? `${local.model} is running on this PC${secs ? `, about ${secs} s a turn` : ""}.`
    : `${local.model} isn't running right now (Ollama not started or still downloading).`;
  return (
    <div className="mt-5 border-t border-edge pt-4">
      <span className="deck-eyebrow">{NAME}'s brain</span>
      <div className="mt-2.5 grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2 text-[12.5px]">
        <span className="text-dim">Your conversations</span>
        <Pick label="First mind for your conversations" current={data.mode} localReady={local.ready}
          onPick={(mode) => void set({ mode })} />
        <span className="text-dim">Background jobs <span className="text-faint">· check-ins, rounds, staff</span></span>
        <Pick label="First mind for background jobs" current={background} localReady={local.ready}
          onPick={(bg) => void set({ background: bg })} />
      </div>
      <p className="mt-2 text-[11.5px] leading-snug text-faint">
        {localLine} Local costs nothing but is slow on this laptop, so it suits jobs nobody is waiting on.
        {brainFallbackNote(data)}
        {data.mode === "local" ? " Photos still go to Claude: the local model can't see them." : ""}
      </p>
      <label className={`mt-2 flex items-center gap-2 text-[12px] ${localOnly(data) ? "text-warn" : "text-dim"}`}>
        <input type="checkbox" checked={!!data.claude_fallback}
          onChange={(e) => { void post("/api/brain", { claude_fallback: e.target.checked }).catch(() => undefined).then(() => reload()); }} />
        Let a local turn fall back to a paid Claude call
      </label>
      <label className="mt-1.5 flex items-center gap-2 text-[12px] text-dim">
        <input type="checkbox" checked={!!data.haiku_jobs}
          onChange={(e) => { void post("/api/brain", { haiku_jobs: e.target.checked }).catch(() => undefined).then(() => reload()); }} />
        Use Haiku for scheduled write-ups (much cheaper, plainer writing)
      </label>
      {local.configured && <QualityGate version={version} localReady={local.ready} model={local.model} />}
      {data.governor && (
        <div className="mt-3">
          <p className={`text-[12px] ${data.governor.over.length ? "text-warn" : "text-dim"}`}>
            <span className="font-mono tabular-nums">{data.governor.line}</span>
          </p>
          <BudgetForm features={[...new Set([...data.governor.features.map((f) => f.purpose), ...(data.jobs?.jobs ?? []).map((j) => j.purpose)])]}
            onSaved={() => void reload()} />
          {data.governor.features.some((f) => f.budget != null) && (
            <ul className="mt-1 space-y-0.5 text-[11.5px] text-faint">
              {data.governor.features.filter((f) => f.budget != null).map((f) => (
                <li key={f.purpose} className="flex justify-between gap-3">
                  <span>{jobName(f.purpose)}</span>
                  <span className={`font-mono tabular-nums ${f.over ? "text-warn" : ""}`}>{usd(f.cost)} of {usd(f.budget ?? 0)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {data.jobs && data.jobs.jobs.length > 0 && (
        <div className="mt-3">
          <div className="flex items-baseline justify-between text-[11px] text-faint">
            <span>Background jobs, last {data.jobs.days} days</span>
            <span className="font-mono tabular-nums">{usd(data.jobs.cost)} · {Math.round(data.jobs.local_share * 100)}% local</span>
          </div>
          <ul className="mt-1.5 space-y-1 text-[12px]">
            {data.jobs.jobs.map((j) => (
              <li key={j.purpose} className="flex items-baseline justify-between gap-3">
                <span className="text-dim">{jobName(j.purpose)} <span className="text-faint">· {j.runs} run{j.runs === 1 ? "" : "s"}{j.local ? `, ${j.local} local` : ""}</span></span>
                <span className="font-mono tabular-nums text-dim">{usd(j.cost)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
