import { useState } from "react";
import { del, post } from "../api";
import type { Basil } from "../useBasil";
import { useAction, useData } from "./useData";
import { EMPTY } from "../empty";
import { skillOrder, skillTitle } from "../skills";
import CountUp from "./CountUp";
import { useGlide } from "../glide";

type Skill = { name: string; description: string; status: string; code?: string; sha256?: string; errors?: string[]; approved_by?: string; author?: string };

/** Skills Basil wrote for himself (HUD 2.0: tiles, hud/research/basil/patterns.md). New or changed code stays off
 *  until you read it and approve it, so anything waiting for you comes first; the code, Revoke and Delete sit behind
 *  a tap on the tile. */
export default function Skills({ basil }: { basil: Basil }) {
  const skills = useData<Skill[]>("/api/skills", basil.version);
  const [open, setOpen] = useState<string>("");
  const [pin, setPin] = useState("");
  const act = useAction();
  const tiles = useGlide<HTMLUListElement>();
  const done = () => skills.reload();
  const list = skillOrder(skills.data ?? []);
  const on = list.filter((s) => s.status === "approved").length;
  const sel = list.find((s) => s.name === open);

  return (
    <div className="deck-card p-4">
      <div className="mb-3 flex items-baseline gap-2">
        <span className="deck-eyebrow">Skills</span>
        {list.length > 0 && <span className="font-mono text-[11px] text-faint"><CountUp value={on} />/<CountUp value={list.length} /> on</span>}
      </div>
      {list.length === 0 && <p className="text-sm text-dim">{EMPTY.skills()}</p>}
      <ul ref={tiles} className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {list.map((s) => (
          <li key={s.name} data-glide={s.name}>
            <button className={`press h-full w-full rounded-2xl bg-raised p-3 text-left ${open === s.name ? "ring-1 ring-glow" : ""}`}
              aria-expanded={open === s.name} onClick={() => setOpen(open === s.name ? "" : s.name)}>
              <span className="flex items-center gap-1.5 text-[13.5px] font-medium">
                {skillTitle(s.name)}
                {s.status !== "approved" && <span className={`text-[11px] ${s.status === "pending" ? "text-warn" : "text-bad"}`}>
                  {s.status === "pending" ? "needs your review" : s.status}</span>}
              </span>
              <span className="mt-1 line-clamp-2 text-[12px] leading-snug text-dim">{s.description}</span>
            </button>
          </li>
        ))}
      </ul>
      {sel && (
        <div className="mt-3 space-y-2 rounded-2xl bg-raised p-3">
          <p className="text-[12.5px] text-dim">{sel.description}</p>
          {sel.errors && sel.errors.length > 0 && <ul className="text-xs text-bad">{sel.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
          {sel.code && <pre className="max-h-80 overflow-auto rounded-md bg-ink p-2 font-mono text-xs">{sel.code}</pre>}
          {sel.status === "pending" && <p className="text-[12px] text-warn">Once approved, this code runs as you on this PC.</p>}
          <div className="flex flex-wrap items-center gap-2">
            {sel.status === "pending" && (
              <>
                {basil.state?.pin_required && <input aria-label="PIN" className="input w-24" type="password" placeholder="PIN" value={pin} onChange={(e) => setPin(e.target.value)} />}
                <button className="btn-primary" onClick={() => void act.run(() => post(`/api/skills/${sel.name}/approve`, { pin, sha256: sel.sha256 }).finally(done))}>Approve</button>
              </>
            )}
            {sel.status === "approved" && <button className="btn" onClick={() => void act.run(() => post(`/api/skills/${sel.name}/revoke`).then(done))}>Revoke</button>}
            <button className="btn-danger" onClick={() => void act.run(() => del(`/api/skills/${sel.name}`).then(() => { setOpen(""); return done(); }))}>Delete</button>
          </div>
        </div>
      )}
      {act.error && <p className="mt-2 text-xs text-bad">{act.error}</p>}
    </div>
  );
}
