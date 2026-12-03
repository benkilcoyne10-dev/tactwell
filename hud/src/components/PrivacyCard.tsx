import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import { useAction, useData } from "./useData";

type Report = {
  stores: { key: string; label: string; count: number; since: string | null; forgettable: boolean }[];
  folders: { key: string; label: string; files: number; mb: number }[];
  leaves: { who: string; what: string; requests: number | null }[];
  note: string;
};

/** What Basil keeps on this PC, what leaves it, and forget (two taps). */
export default function PrivacyCard({ version }: { version: number }) {
  const privacy = useData<Report>("/api/privacy", version, 5 * 60_000);
  const act = useAction();
  const [tab, setTab] = useState<"keeps" | "leaves" | null>(null);
  const [armed, setArmed] = useState("");
  const data = privacy.data;
  if (!data) return null;
  const forget = (what: string) => {
    if (armed !== what) return setArmed(what);
    setArmed("");
    void act.run(() => post("/api/privacy/forget", { what, confirm: what }).then(() => privacy.reload()));
  };
  return (
    <div className="panel">
      <div className="label">What {NAME} keeps</div>
      <div className="mt-2 flex gap-1.5 text-[12px]">
        {(["keeps", "leaves"] as const).map((t) => (
          <button key={t} className={`chip ${tab === t ? "chip-glow" : "hover:text-text"}`} aria-expanded={tab === t}
            onClick={() => { setTab(tab === t ? null : t); setArmed(""); }}>
            {t === "keeps" ? "on this PC" : `leaves it · ${data.leaves.length}`}
          </button>
        ))}
      </div>
      {tab === "keeps" && (
        <>
          <ul className="mt-2 divide-y divide-white/[0.05]">
            {data.stores.map((s) => (
              <li key={s.key} className="flex items-center gap-2 py-1.5 text-[13px]">
                <div className="min-w-0 flex-1">
                  <div className="truncate">{s.label}</div>
                  {s.since && <div className="text-[11.5px] text-faint">since {s.since}</div>}
                </div>
                <span className="shrink-0 tabular-nums">{s.count.toLocaleString()}</span>
                {s.forgettable && s.count > 0 && (
                  <button className={`chip shrink-0 ${armed === s.key ? "chip-warn" : "hover:text-text"}`} onClick={() => forget(s.key)}>
                    {armed === s.key ? "forget all?" : "forget"}
                  </button>
                )}
              </li>
            ))}
            {data.folders.map((f) => (
              <li key={f.key} className="flex items-center gap-2 py-1.5 text-[13px]">
                <span className="min-w-0 flex-1 truncate">{f.label}</span>
                <span className="shrink-0 text-[11.5px] tabular-nums text-faint">{f.files.toLocaleString()} files · {f.mb} MB</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11.5px] leading-snug text-faint">{data.note}</p>
        </>
      )}
      {tab === "leaves" && <p className="mt-2 text-[11.5px] text-faint">Not counted: Claude's web searches, your browser's fonts and pictures, Claude Code runs.</p>}
      {tab === "leaves" && (
        <ul className="mt-2 divide-y divide-white/[0.05]">
          {data.leaves.map((l) => (
            <li key={`${l.who} ${l.what}`} className="py-1.5">
              <div className="text-[13px]">{l.who}</div>
              <div className="break-words text-[11.5px] leading-snug text-faint">{l.what}</div>
            </li>
          ))}
        </ul>
      )}
      {act.error && <p className="mt-2 text-[12px] text-bad">{act.error}</p>}
    </div>
  );
}
