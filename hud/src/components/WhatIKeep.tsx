import { useEffect, useState } from "react";
import { api, post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Kind = { key: string; label: string; what: string; note: string; where: string; count: number;
  first: string; last: string; deletable: boolean };
type Armed = { kind: string; token: string; ask: string; expires_in: number };

/** Every kind of data Basil keeps on the PC: how much, from when to when, where. Export any kind as JSON;
 *  delete a kind with two taps (the second within a minute). */
export default function WhatIKeep({ version }: { version: number }) {
  const { data, reload } = useData<{ kinds: Kind[]; total: number }>("/api/keep", version);
  const [armed, setArmed] = useState<Armed | null>(null);
  const [left, setLeft] = useState(0);

  useEffect(() => {
    if (!armed) return;
    setLeft(armed.expires_in);
    const id = window.setInterval(() => setLeft((s) => {
      if (s <= 1) { setArmed(null); return 0; }
      return s - 1;
    }), 1000);
    return () => window.clearInterval(id);
  }, [armed]);

  const exportKind = async (k: Kind) => {
    try {
      const out = await api<unknown>(`/api/keep/${k.key}/export`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `basil-${k.key}.json`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Export failed", { tone: "warn" });
    }
  };

  const tapDelete = async (k: Kind) => {
    try {
      if (armed?.kind === k.key) {
        const r = await post<{ deleted: number }>(`/api/keep/${k.key}/delete`, { token: armed.token });
        setArmed(null);
        toast(`Deleted ${r.deleted} ${k.label.toLowerCase()}`, { tone: "done" });
        reload();
      } else {
        setArmed(await post<Armed>(`/api/keep/${k.key}/delete`, {}));
      }
    } catch (e) {
      setArmed(null);
      toast(e instanceof Error ? e.message : "Couldn't delete", { tone: "warn" });
    }
  };

  const kinds = data?.kinds ?? [];
  return (
    <div className="panel">
      <span className="label">What I keep</span>
      <p className="mt-1 text-xs text-dim">
        Stored on this PC{data ? ` · ${data.total.toLocaleString()} records` : ""}; some is sent to the services Systems lists. Export any kind.
      </p>
      <ul className="mt-2 divide-y divide-white/[0.06] text-sm">
        {kinds.map((k) => (
          <li key={k.key} className="py-2.5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1 basis-52">
                <div className="flex items-baseline gap-2">
                  <span className="text-text">{k.label}</span>
                  <span className="font-mono text-[12px] text-dim">{k.count.toLocaleString()}</span>
                </div>
                <div className="text-xs text-faint">{k.what}</div>
                <div className="mt-0.5 text-[11px] text-faint">
                  {k.count > 0 && k.first ? `${k.first} → ${k.last} · ` : ""}{k.where}
                </div>
              </div>
              <div className="flex shrink-0 gap-1.5">
                <button className="btn-ghost text-xs" disabled={k.count === 0} onClick={() => void exportKind(k)}
                  aria-label={`Export ${k.label}`}>Export</button>
                {k.deletable && (
                  <button className={armed?.kind === k.key ? "btn-danger text-xs" : "btn-ghost text-xs"} disabled={k.count === 0}
                    onClick={() => void tapDelete(k)} aria-label={armed?.kind === k.key ? `Confirm deleting ${k.label}` : `Delete ${k.label}`}>
                    {armed?.kind === k.key ? `Tap to confirm (${left}s)` : "Delete"}
                  </button>
                )}
              </div>
            </div>
            {armed?.kind === k.key && (
              <p className="mt-1.5 text-xs text-warn" role="alert">{armed.ask}{k.note ? ` ${k.note}` : ""}</p>
            )}
            {armed?.kind !== k.key && !k.deletable && k.note && <p className="mt-1 text-[11px] text-faint">{k.note}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}
