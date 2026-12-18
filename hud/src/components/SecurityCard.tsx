import { useState } from "react";
import { post } from "../api";
import { securityView, type SecStatus } from "../security";
import CountUp from "./CountUp";
import Fresh from "./Fresh";
import { toast } from "./Toasts";
import { useData } from "./useData";

const DOT: Record<string, string> = { bad: "bg-bad", warn: "bg-warn", info: "bg-sky", unknown: "bg-sky", ok: "bg-glow" };
const TEXT: Record<string, string> = { bad: "text-bad", warn: "text-warn", unknown: "text-sky", ok: "text-glow" };

/** Garlic's nightly security sweep on Systems: the summary, each finding with its fix, what got fixed since the
 *  last sweep, the info notes, and a "Sweep now" button. Read-only apart from running a sweep. */
export default function SecurityCard({ version }: { version: number }) {
  const s = useData<SecStatus>("/api/security", version, 10 * 60000);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  if (!s.data) return null;
  const v = securityView(s.data, Date.now());
  const sweep = async () => {
    setBusy(true);
    try {
      const out = await post<SecStatus>("/api/security/sweep");
      toast(out?.summary || "Sweep done", { icon: "shield", tone: out?.findings?.length ? "warn" : "done" });
      await s.reload();
    } catch { toast("Garlic couldn't finish the sweep", { tone: "warn" }); } finally { setBusy(false); }
  };
  const when = s.data.checked_at
    ? new Date(s.data.checked_at).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })
    : "first sweep tonight";
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="deck-eyebrow">Security · Garlic</span>
        <Fresh at={s.updatedAt} error={s.error} />
        <span className={`ml-auto font-mono text-[11px] ${v.stale ? "text-warn" : "text-faint"}`}
          title={v.stale ? "Garlic sweeps every night; this one is more than a day and a half old" : undefined}>{when}</span>
        <button className="chip py-0.5 text-[11px]" disabled={busy} onClick={sweep}>{busy ? "sweeping…" : "Sweep now"}</button>
      </div>
      <p className={`mt-1.5 text-[12.5px] ${TEXT[v.tone]}`}>{s.data.summary}</p>
      {v.findings.length > 0 && (
        <ul className="mt-2 space-y-2">
          {v.findings.map((f) => (
            <li key={f.key} className="flex items-start gap-2 text-[12.5px] leading-snug">
              <span className={`dot mt-1.5 ${DOT[f.status] ?? "bg-warn"}`} />
              <div className="min-w-0 flex-1">
                <p>{f.name}{f.isNew && <span className="chip ml-1.5 py-0 text-[10.5px] text-warn">new</span>}</p>
                <p className="text-[11.5px] text-dim">{f.detail}</p>
                {f.fix && <p className="text-[11.5px] text-glow">Fix: {f.fix}</p>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {v.resolved.length > 0 && (
        <p className="mt-2 text-[11.5px] text-sky">Fixed since the last sweep: {v.resolved.map((r) => r.name).join(", ")}.</p>
      )}
      {v.total > 0 && (
        <button className="mt-2 text-[11.5px] text-faint hover:text-text" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          <CountUp value={v.clear} /> of {v.total} checks clear{v.notes.length ? ` · ${v.notes.length} note${v.notes.length === 1 ? "" : "s"}` : ""} {open ? "▴" : "▾"}
        </button>
      )}
      {open && (
        <ul className="mt-1.5 grid gap-1 text-[11.5px] sm:grid-cols-2">
          {s.data.checks.map((c) => (
            <li key={c.key} className="flex items-start gap-1.5" title={c.detail}>
              <span className={`dot mt-1 ${DOT[c.status] ?? "bg-faint"}`} />
              <span className="min-w-0"><span className="text-dim">{c.name}</span>{c.status !== "ok" && <span className="block text-faint">{c.detail}</span>}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
