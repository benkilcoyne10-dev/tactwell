import { useState } from "react";
import { post } from "../api";
import { comboOf, type Page } from "../besideWords";
import { useData } from "./useData";

/** Right beside you: the hotkey's small window. Off until switched on here; says what it looks at and what it keeps. */
export default function BesideSettings({ version }: { version: number }) {
  const { data, reload } = useData<Page>("/api/beside", version, 60000);
  const [why, setWhy] = useState("");
  const [app, setApp] = useState("");
  if (!data?.supported) return null;
  const save = async (change: object) => {
    setWhy("");
    try { await post("/api/beside", change); } catch (e) { setWhy((e as Error).message); }
    void reload();
  };
  return (
    <div className="mt-5 flex items-start gap-3 border-t border-white/[0.06] pt-4">
      <button className="switch mt-0.5 shrink-0" role="switch" aria-checked={data.on} data-on={data.on} aria-label="Right beside you"
        onClick={() => void save({ on: !data.on })} />
      <div className="min-w-0 flex-1 text-[13px]">
        <span className="deck-eyebrow">Right beside you</span>
        <p className="mt-0.5 text-[11.5px] leading-snug text-faint">{data.on ? `Press ${data.hotkey} in any app to ask.` : "Off. Turn it on to ask from any app with one hotkey."} {data.keeps} {data.where}</p>
        {(why || data.problem) && <p className="mt-1.5 text-[12px] text-warn">{why || data.problem}</p>}
        {data.on && (
          <>
            <input className="input mt-2.5 max-w-56" readOnly value={data.hotkey} aria-label="Hotkey: press a new one to change it"
              onKeyDown={(e) => { const combo = comboOf(e); if (combo) { e.preventDefault(); void save({ hotkey: combo }); } }} />
            <p className="mt-1 text-[11.5px] text-faint">Click it and press a new hotkey. One another app uses is left alone.</p>
            <form className="mt-2.5 flex max-w-80 gap-2" onSubmit={(e) => { e.preventDefault(); if (app.trim()) { void save({ block: app }); setApp(""); } }}>
              <input className="input min-w-0 flex-1" value={app} onChange={(e) => setApp(e.target.value)} placeholder="signal.exe" aria-label="An app to never read" />
              <button className="btn shrink-0">Never read</button>
            </form>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {data.blocked.map((b) => (
                <button key={b} className="chip hover:text-text" aria-label={`Allow ${b} again`} onClick={() => void save({ blocked: data.blocked.filter((x) => x !== b) })}>{b} ×</button>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
