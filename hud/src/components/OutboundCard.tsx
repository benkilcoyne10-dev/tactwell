import { NAME } from "../brand";
import { useState } from "react";
import { hostRows, type Host } from "../outbound";
import { useData } from "./useData";

type Map = { hosts: Host[]; outside?: number; local?: number; summary: string; not_covered?: string };

/** Every outside host Basil's code has contacted: who asked, and when it last did. */
export default function OutboundCard({ version }: { version: number }) {
  const { data } = useData<Map>("/api/outbound", version, 5 * 60_000);
  const [open, setOpen] = useState(false);
  const [home, setHome] = useState(false);
  if (!data) return null;
  const rows = hostRows(data.hosts, home, Date.now());
  return (
    <div className="panel">
      <div className="flex items-baseline gap-2">
        <span className="label flex-1">Where {NAME} connects</span>
        <span className="font-mono text-[24px] leading-none text-glow">{data.outside ?? 0}</span>
        <span className="text-[12px] text-faint">outside hosts</span>
      </div>
      {data.hosts.length === 0 ? <p className="mt-2 text-[13px] text-faint">{data.summary}</p> : (
        <button className="chip mt-2 hover:text-text" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? "hide" : "show hosts"}</button>
      )}
      {open && (
        <>
          <div className="mt-2 flex gap-1.5 text-[12px]">
            <button className={`chip ${home ? "hover:text-text" : "chip-glow"}`} aria-pressed={!home} onClick={() => setHome(false)}>outside · {data.outside ?? 0}</button>
            <button className={`chip ${home ? "chip-glow" : "hover:text-text"}`} aria-pressed={home} onClick={() => setHome(true)}>this PC and house · {data.local ?? 0}</button>
          </div>
          <ul className="mt-2 divide-y divide-white/[0.05]">
            {rows.map((r) => (
              <li key={r.host} className="py-1.5">
                <div className="flex items-baseline gap-2 text-[13px]">
                  <span className="min-w-0 flex-1 truncate" title={r.host}>{r.host}</span>
                  {r.fresh && <span className="chip chip-glow">new</span>}
                  <span className="shrink-0 text-[11.5px] text-faint">{r.when}</span>
                </div>
                <div className="text-[11.5px] text-faint">{r.who} · {r.count.toLocaleString()} request{r.count === 1 ? "" : "s"}</div>
              </li>
            ))}
          </ul>
          {data.not_covered && <p className="mt-2 text-[11.5px] leading-snug text-faint">Not covered: {data.not_covered}</p>}
        </>
      )}
    </div>
  );
}
